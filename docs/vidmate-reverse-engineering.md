# VidMate 6.0302 static reverse-engineering notes

**Status:** APK verified; host APK decompiled; embedded Shadow plugin recovered and is being decompiled. Feature-level plugin analysis and Mobster implementation are still in progress.

## Binary identity

- Candidate file: `vidmate_v6.0302_20260911110128_encrypt.apk`
- Android package from decoded manifest: `com.video.fun.app`
- Host application class: `com.nemo.vidmate.MyApplication`
- Plugin version in bundled config: `60302`
- APK size: `35,305,241` bytes
- APK SHA-256 (verified on runner): `4fe910de0ad764db6ef78a2dbba2ecebf2a60073c32a97228c4ebf9302d41ed2`

## Verified host/plugin architecture

This is not a monolithic APK. The host embeds Tencent Shadow as a dynamic plugin host. The manifest declares proxy activities for the plugin's main, search, browser, detail, share-webview, and player screens. The host delegates these activities to the plugin runtime.

Relevant host code recovered by JADX:

- `com.nemo.vidmate.update.b` — main-process plugin initialization workflow.
- `com.tencent.shadow.core.manager.installplugin.PluginConfig` — parses plugin config, part keys, file name, hash and version.
- `com.tencent.shadow.core.manager.installplugin.UnpackManager` — plugin unpack/install support.
- `com.tencent.shadow.core.manager.installplugin.encrypt.DecryptManager` — selects decryptor by configured encryption type.
- `S1.e` — registers the VidMate decryptor and coordinates use of the bundled plugin.
- `I1.a` — implementation of the host-registered `xor` decryptor.
- `com.nemo.vidmate.update.b.f(...)` — copies the configured embedded asset to a temporary APK, decrypts it, installs the plugin and updates the plugin config.

The host's plugin manager uses the `vidmate` part key and Tencent Shadow's plugin class loader. The plugin runtime can load its classes and components without declaring all of them as normal host application components.

## Embedded plugin recovery

The host's `assets/config.json` identifies the plugin:

```json
{
  "plugins": [{
    "partKey": ["vidmate", "remote", "core"],
    "pluginVersion": "60302",
    "apkName": "4672692053",
    "hash": "597C1F34C580CB607F79A957A42DCF60",
    "abi": "arm-v78a",
    "encryptType": "xor",
    "encryptParams": "1207"
  }]
}
```

The host decryptor applies a repeating single-byte XOR key derived from the integer `encryptParams`. Its low byte is `1207 & 0xff = 0xB7`.

Applying that transformation to `assets/4672692053` produces a valid APK/ZIP:

- ZIP integrity test: passed (all 4,930 entries checked).
- Decrypted payload MD5: `597C1F34C580CB607F79A957A42DCF60`, matching the MD5 recorded in VidMate's own config.
- Decrypted payload SHA-256: `24f6f998e6d987634f92ffc878744946d6cef6d4f46788c7b01298c1bc2f5534`.
- Primary DEX files: `classes.dex`, `classes2.dex`, `classes3.dex`, `classes4.dex`, `classes5.dex`.
- Additional DEX in plugin assets: `assets/ht_resource/app_dex_10000020.dex`.
- Native libraries include `libvidmatecodec.so`, `libapkpatch.so`, `libun7z.so`, `libmmkv.so` and other vendor/runtime libraries.

This confirms that the large encrypted host asset is the actual feature plugin, not random data or a plain media cache.

## Host capabilities visible from manifest

The host declares storage, network, notification, wake-lock, overlay, package-install and foreground-service related permissions. This is a component/permission inventory only; a manifest permission does not prove that a particular feature works or is used during every session.

## Toolchain and reproducibility

- JADX 1.5.7 (release archive SHA-256 checked)
- Apktool 3.0.3 (JAR SHA-256 checked)
- APK integrity verified before decompilation.
- GitHub Actions analysis run: [44631826715](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/44631826715)

## Next analysis tasks

1. Finish JADX and Apktool decompilation of the recovered plugin APK.
2. Identify the plugin's browser, extraction, format-selection, download manager, media player, and storage workflows.
3. Trace relevant extractors and network calls, separating app-owned code from embedded SDKs/advertising.
4. Compare each flow to Mobster's existing implementation.
5. Implement independently developed equivalents on the Mobster feature branch, with focused build/tests and explicit runtime-validation notes.

This is interoperability-oriented analysis of application behaviour and architecture. It does not reproduce proprietary source in Mobster or attempt to decrypt DRM-protected streams.
