#import <ApplicationServices/ApplicationServices.h>
#import <Cocoa/Cocoa.h>

static CFMachPortRef eventTap = NULL;

static id AXAttribute(AXUIElementRef element, CFStringRef attribute) {
  CFTypeRef value = NULL;
  if (AXUIElementCopyAttributeValue(element, attribute, &value) != kAXErrorSuccess || !value) return nil;
  return CFBridgingRelease(value);
}

static void Emit(NSDictionary *payload) {
  NSError *error = nil;
  NSData *data = [NSJSONSerialization dataWithJSONObject:payload options:0 error:&error];
  if (!data || error) return;
  NSString *line = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
  if (!line) return;
  fprintf(stdout, "%s\n", line.UTF8String);
  fflush(stdout);
}

static void EmitSelection(CGPoint point) {
  AXUIElementRef systemElement = AXUIElementCreateSystemWide();
  AXUIElementRef application = (__bridge AXUIElementRef)AXAttribute(systemElement, kAXFocusedApplicationAttribute);
  CFRelease(systemElement);
  if (!application) return;

  pid_t processID = 0;
  AXUIElementGetPid(application, &processID);
  NSRunningApplication *runningApplication = [NSRunningApplication runningApplicationWithProcessIdentifier:processID];
  NSString *applicationName = runningApplication.localizedName ?: AXAttribute(application, kAXTitleAttribute) ?: @"其他应用";
  AXUIElementRef focusedElement = (__bridge AXUIElementRef)AXAttribute(application, kAXFocusedUIElementAttribute);
  if (!focusedElement) return;
  NSString *selectedText = AXAttribute(focusedElement, kAXSelectedTextAttribute);
  NSString *trimmedText = [selectedText stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
  if (!trimmedText.length) return;

  Emit(@{
    @"type": @"selection",
    @"text": trimmedText,
    @"sourceApp": applicationName,
    @"x": @(point.x),
    @"y": @(point.y),
  });
}

static CGEventRef EventTapCallback(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *userInfo) {
  if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
    if (eventTap) CGEventTapEnable(eventTap, true);
  } else if (type == kCGEventLeftMouseUp) {
    CGPoint point = CGEventGetLocation(event);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 80 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
      EmitSelection(point);
    });
  }
  return event;
}

int main(void) {
  @autoreleasepool {
    if (!AXIsProcessTrusted()) {
      Emit(@{ @"type": @"status", @"status": @"accessibility-denied" });
      return 0;
    }
    CGEventMask mouseUpMask = CGEventMaskBit(kCGEventLeftMouseUp);
    eventTap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap, kCGEventTapOptionListenOnly, mouseUpMask, EventTapCallback, NULL);
    if (!eventTap) {
      Emit(@{ @"type": @"status", @"status": @"event-tap-unavailable" });
      return 0;
    }
    CFRunLoopSourceRef source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, eventTap, 0);
    CFRunLoopAddSource(CFRunLoopGetCurrent(), source, kCFRunLoopCommonModes);
    CGEventTapEnable(eventTap, true);
    Emit(@{ @"type": @"status", @"status": @"ready" });
    CFRunLoopRun();
  }
  return 0;
}
