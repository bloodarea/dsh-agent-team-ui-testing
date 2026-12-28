# Native Frida agent bundle notices

`native-agent.bundle.js` is generated from `native-agent.js` and the packages below with
`npm run build:android-agent` (Frida 17 no longer includes the Java bridge in its default agent).

- **frida-java-bridge 7.0.13** — LGPL-2.0 WITH WxWindows-exception-3.1; https://github.com/frida/frida-java-bridge
- **frida-compile 19.1.0** — build-time compiler; https://github.com/frida/frida-compile

`native-agent.js` is project source. Keep the generated bundle and this notice with the plugin.
