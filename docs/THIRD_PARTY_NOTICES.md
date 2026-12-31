# Third-party notices

Soyogi itself is under the MIT License (see `LICENSE`). This file covers what it
includes or uses from others.

## Libraries installed separately

These are not part of this repository; `uv` downloads them from PyPI. Their licenses
come with the packages. Whoever distributes Soyogi together with them, for example as
an executable, has to meet the terms of those licenses too.

| Library | License |
|---|---|
| [PySide6 Essentials](https://pyside.org) (Qt for Python, with Qt) | LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only |
| [HardwareMonitor](https://github.com/snip3rnick/PyHardwareMonitor) | BSD-3-Clause |
| [LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (included in HardwareMonitor, along with the .NET libraries it uses, which have their own licenses) | MPL-2.0 |
| [Python.NET](https://github.com/pythonnet/pythonnet) and [clr-loader](https://github.com/pythonnet/clr-loader) (used by HardwareMonitor) | MIT |

The [PawnIO](https://pawnio.eu/) driver (GPL-2.0-or-later with an exception) is installed
by the user and is not included either.

## Included in this repository

Most colors in `src/soyogi/theme.py` are those of the "Dark Modern" theme of Visual Studio
Code.

Source: https://github.com/microsoft/vscode

```text
MIT License

Copyright (c) 2015 - present Microsoft Corporation

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
