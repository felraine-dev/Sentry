# What ships with Sentry for Windows

[About Sentry](../README.md) · [Release notes](../RELEASE_NOTES.md) · [Release checklist](../RELEASING.md)

Sentry packages the desktop app, its local scanner and the libraries they need. The installer and portable ZIP include four files that explain the terms for those components. Keep them beside `Sentry.exe`.

| File | What it covers |
| --- | --- |
| `LICENSE.txt` | Sentry's own [MIT license](../LICENSE) |
| `Inter-LICENSE.txt` | The Inter typeface used in the desktop interface |
| `THIRD-PARTY-NOTICES.txt` | Credits, licenses and notices for bundled dependencies |
| `THIRD-PARTY-SOURCES.zip` | The corresponding source archives for five MPL 2.0 dependencies |

For installation and your first scan, see the [Windows guide](../guides/desktop.md). For package testing and future releases, see the [Windows test matrix](WINDOWS-TESTING.md) and [code signing guide](WINDOWS-SIGNING.md).

## Third-party notice sources

These files supplement the license texts installed by the package managers. They are inputs to the Windows desktop build. They do not grant a license to Sentry itself. Retain the upstream wording and attribution when updating them. The checked-in copies normalize line endings and trailing spaces.

The [Microsoft runtime review](MICROSOFT-RUNTIME.md) covers the Visual C++ files supplied through Python, the WebView2 deployment method and how to compare the Windows packages with upstream archives.

| Local files under licenses | Exact upstream material |
| --- | --- |
| webview2-LICENSE.txt and webview2-NOTICE.txt | [Microsoft.Web.WebView2 1.0.3800.47](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3800.47) package root LICENSE.txt and NOTICE.txt. Its runtimes/win-x64/native/WebView2Loader.dll matched the GNU build byte for byte. |
| webview2-rs.txt | The MIT text shared by [webview2-com and webview2-com-sys](https://github.com/wravery/webview2-rs/blob/edc2caf886175ccaebe86078c9cfe1ae2a187328/LICENSE) and [webview2-com-macros](https://github.com/wravery/webview2-rs/blob/dffa41a8a46d3f5565eefbff2de57d38d399f158/LICENSE). The crates omit this workspace file. |
| alloc-stdlib.txt | [Dropbox workspace license](https://github.com/dropbox/rust-alloc-no-stdlib/blob/0a81fd6928ea3b33c8cd484aa4575d50ffb98012/LICENSE) for alloc-stdlib 0.3.0. |
| cpython-3.14.7.txt | The incorporated software section of [CPython 3.14.7 license documentation](https://github.com/python/cpython/blob/v3.14.7/Doc/license.rst). The generator also reads the Windows installation's LICENSE.txt. Some upstream acknowledgements cover optional modules omitted from Sentry. |
| openssl-3.5.7.txt | The copyright block from the [OpenSSL README](https://github.com/openssl/openssl/blob/openssl-3.5.7/README.md) and [license](https://github.com/openssl/openssl/blob/openssl-3.5.7/LICENSE.txt). |
| xz.txt and zlib-ng.txt | [XZ 5.2.5 liblzma](https://github.com/tukaani-project/xz/blob/v5.2.5/COPYING) and [zlib-ng 2.2.4](https://github.com/zlib-ng/zlib-ng/blob/2.2.4/LICENSE.md) from the [CPython Windows build inputs](https://github.com/python/cpython/blob/v3.14.7/PCbuild/python.props). |
| mingw-w64.txt | [MinGW-w64 14.0.0 runtime notices](https://github.com/mingw-w64/mingw-w64/blob/v14.0.0/COPYING.MinGW-w64-runtime/COPYING.MinGW-w64-runtime.txt) for the Windows GNU toolchain. |
| gcc-exception.txt and gcc-gpl.txt | [GCC 16.2 runtime exception](https://github.com/gcc-mirror/gcc/blob/releases/gcc-16.2.0/COPYING.RUNTIME) and [accompanying GPL](https://github.com/gcc-mirror/gcc/blob/releases/gcc-16.2.0/COPYING3). These cover applicable runtime components. |
| nsis.txt | The local Tauri bundler's [NSIS 3.13](https://nsis.sourceforge.io/License) COPYING, Modern UI 2 and NSISdl license files, and both license files from [nsis_tauri_utils 0.6.1](https://github.com/tauri-apps/nsis-tauri-utils). The installer uses zlib. The upstream text also covers unused compression options. |

For a new version, verify the package or source revision, check for changed notices and source obligations, and update the attribution and checks together. A checksum only binds a file to the reviewed input. It does not establish permission to distribute it.
