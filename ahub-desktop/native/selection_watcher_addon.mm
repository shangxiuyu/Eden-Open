#include <ApplicationServices/ApplicationServices.h>
#include <Cocoa/Cocoa.h>
#include <node_api.h>
#include <uv.h>

#include <mutex>
#include <string>

namespace {

struct SelectionEvent { std::string text; std::string sourceApp; double x; double y; };

CFMachPortRef eventTap = nullptr;
CFRunLoopSourceRef eventTapSource = nullptr;
uv_async_t asyncHandle;
bool asyncInitialized = false;
napi_env addonEnv = nullptr;
napi_ref callbackRef = nullptr;
std::mutex selectionMutex;
SelectionEvent pendingSelection;
bool hasPendingSelection = false;
uint64_t mouseUpEventCount = 0;

id AXAttribute(AXUIElementRef element, CFStringRef attribute) {
  CFTypeRef value = nullptr;
  if (AXUIElementCopyAttributeValue(element, attribute, &value) != kAXErrorSuccess || !value) return nil;
  return CFBridgingRelease(value);
}

void SendSelectionToJavaScript(uv_async_t*) {
  SelectionEvent selection;
  {
    std::lock_guard<std::mutex> lock(selectionMutex);
    if (!hasPendingSelection || !callbackRef) return;
    selection = pendingSelection;
    hasPendingSelection = false;
  }
  napi_handle_scope scope;
  if (napi_open_handle_scope(addonEnv, &scope) != napi_ok) return;
  napi_value callback, global, payload, value;
  napi_get_reference_value(addonEnv, callbackRef, &callback);
  napi_get_global(addonEnv, &global);
  napi_create_object(addonEnv, &payload);
  napi_create_string_utf8(addonEnv, selection.text.c_str(), NAPI_AUTO_LENGTH, &value);
  napi_set_named_property(addonEnv, payload, "text", value);
  napi_create_string_utf8(addonEnv, selection.sourceApp.c_str(), NAPI_AUTO_LENGTH, &value);
  napi_set_named_property(addonEnv, payload, "sourceApp", value);
  napi_create_double(addonEnv, selection.x, &value);
  napi_set_named_property(addonEnv, payload, "x", value);
  napi_create_double(addonEnv, selection.y, &value);
  napi_set_named_property(addonEnv, payload, "y", value);
  napi_call_function(addonEnv, global, callback, 1, &payload, nullptr);
  napi_close_handle_scope(addonEnv, scope);
}

void CaptureSelection(CGPoint point) {
  @autoreleasepool {
    AXUIElementRef systemElement = AXUIElementCreateSystemWide();
    AXUIElementRef application = (__bridge AXUIElementRef)AXAttribute(systemElement, kAXFocusedApplicationAttribute);
    CFRelease(systemElement);
    if (!application) return;
    pid_t processID = 0;
    AXUIElementGetPid(application, &processID);
    NSString* appName = [NSRunningApplication runningApplicationWithProcessIdentifier:processID].localizedName;
    if (!appName) appName = AXAttribute(application, kAXTitleAttribute);
    AXUIElementRef focusedElement = (__bridge AXUIElementRef)AXAttribute(application, kAXFocusedUIElementAttribute);
    if (!focusedElement) return;
    NSString* selectedText = AXAttribute(focusedElement, kAXSelectedTextAttribute);
    NSString* trimmedText = [selectedText stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (!trimmedText.length) return;
    {
      std::lock_guard<std::mutex> lock(selectionMutex);
      pendingSelection = { std::string(trimmedText.UTF8String ?: ""), std::string((appName ?: @"其他应用").UTF8String ?: "其他应用"), point.x, point.y };
      hasPendingSelection = true;
    }
    uv_async_send(&asyncHandle);
  }
}

CGEventRef EventTapCallback(CGEventTapProxy, CGEventType type, CGEventRef event, void*) {
  if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
    if (eventTap) CGEventTapEnable(eventTap, true);
  } else if (type == kCGEventLeftMouseUp) {
    mouseUpEventCount += 1;
    CGPoint point = CGEventGetLocation(event);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 80 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ CaptureSelection(point); });
  }
  return event;
}

void StopWatcher() {
  if (eventTapSource) { CFRunLoopRemoveSource(CFRunLoopGetMain(), eventTapSource, kCFRunLoopCommonModes); CFRelease(eventTapSource); eventTapSource = nullptr; }
  if (eventTap) { CFMachPortInvalidate(eventTap); CFRelease(eventTap); eventTap = nullptr; }
  if (callbackRef) { napi_delete_reference(addonEnv, callbackRef); callbackRef = nullptr; }
}

napi_value Start(napi_env env, napi_callback_info info) {
  size_t count = 1; napi_value args[1]; napi_get_cb_info(env, info, &count, args, nullptr, nullptr);
  napi_valuetype type;
  if (count != 1 || napi_typeof(env, args[0], &type) != napi_ok || type != napi_function) { napi_throw_type_error(env, nullptr, "start requires a callback"); return nullptr; }
  StopWatcher(); addonEnv = env; napi_create_reference(env, args[0], 1, &callbackRef);
  if (!asyncInitialized) { uv_async_init(uv_default_loop(), &asyncHandle, SendSelectionToJavaScript); asyncInitialized = true; }
  napi_value result;
  if (!AXIsProcessTrusted()) { napi_get_boolean(env, false, &result); return result; }
  eventTap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap, kCGEventTapOptionListenOnly, CGEventMaskBit(kCGEventLeftMouseUp), EventTapCallback, nullptr);
  if (!eventTap) { napi_get_boolean(env, false, &result); return result; }
  eventTapSource = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, eventTap, 0);
  CFRunLoopAddSource(CFRunLoopGetMain(), eventTapSource, kCFRunLoopCommonModes);
  CGEventTapEnable(eventTap, true); napi_get_boolean(env, true, &result); return result;
}

napi_value Stop(napi_env env, napi_callback_info) { StopWatcher(); napi_value result; napi_get_undefined(env, &result); return result; }
napi_value GetStatus(napi_env env, napi_callback_info) {
  napi_value result, value;
  napi_create_object(env, &result);
  napi_get_boolean(env, AXIsProcessTrusted(), &value);
  napi_set_named_property(env, result, "accessibilityTrusted", value);
  napi_get_boolean(env, CGPreflightListenEventAccess(), &value);
  napi_set_named_property(env, result, "inputMonitoringTrusted", value);
  napi_create_double(env, static_cast<double>(mouseUpEventCount), &value);
  napi_set_named_property(env, result, "mouseUpEventCount", value);
  napi_get_boolean(env, eventTap != nullptr, &value);
  napi_set_named_property(env, result, "eventTapActive", value);
  return result;
}
napi_value RequestInputMonitoring(napi_env env, napi_callback_info) {
  CGRequestListenEventAccess();
  napi_value result;
  napi_get_boolean(env, CGPreflightListenEventAccess(), &result);
  return result;
}
napi_value Init(napi_env env, napi_value exports) {
  addonEnv = env;
  napi_property_descriptor properties[] = {
    { "start", nullptr, Start, nullptr, nullptr, nullptr, napi_default, nullptr },
    { "stop", nullptr, Stop, nullptr, nullptr, nullptr, napi_default, nullptr },
    { "getStatus", nullptr, GetStatus, nullptr, nullptr, nullptr, napi_default, nullptr },
    { "requestInputMonitoring", nullptr, RequestInputMonitoring, nullptr, nullptr, nullptr, napi_default, nullptr },
  };
  napi_define_properties(env, exports, 4, properties); return exports;
}
}  // namespace

NAPI_MODULE(NODE_GYP_MODULE_NAME, Init)
