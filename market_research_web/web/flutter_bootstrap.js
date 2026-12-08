{{flutter_js}}
{{flutter_build_config}}
for (const build of _flutter.buildConfig.builds) {
  if (build.mainJsPath) build.mainJsPath += '?v=20261208-welcome1';
}
_flutter.loader.load({
  config: { canvasKitBaseUrl: "/research/canvaskit/" }
}).catch(function () {
  window.dispatchEvent(new Event("ithute-startup-error"));
});
