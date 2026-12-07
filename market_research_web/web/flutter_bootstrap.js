{{flutter_js}}
{{flutter_build_config}}
_flutter.loader.load({
  config: { canvasKitBaseUrl: "/research/canvaskit/" }
}).catch(function () {
  window.dispatchEvent(new Event("ithute-startup-error"));
});
