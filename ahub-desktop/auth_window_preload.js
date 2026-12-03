(function () {
  try {
    const FIREFOX_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0';
    const defineGetter = function (target, key, getter) {
      try {
        Object.defineProperty(target, key, {
          configurable: true,
          enumerable: true,
          get: getter,
        });
      } catch (_) {}
    };

    defineGetter(navigator, 'webdriver', function () { return undefined; });
    defineGetter(navigator, 'userAgent', function () { return FIREFOX_UA; });
    defineGetter(navigator, 'appVersion', function () { return '5.0 (Macintosh)'; });
    defineGetter(navigator, 'platform', function () { return 'MacIntel'; });
    defineGetter(navigator, 'vendor', function () { return ''; });
    defineGetter(navigator, 'languages', function () { return ['zh-CN', 'zh', 'en']; });
    defineGetter(navigator, 'language', function () { return 'zh-CN'; });
    defineGetter(navigator, 'userAgentData', function () { return undefined; });

    try {
      Object.defineProperty(window, 'chrome', {
        configurable: true,
        enumerable: false,
        get: function () { return undefined; },
      });
    } catch (_) {}
  } catch (_) {}
})();
