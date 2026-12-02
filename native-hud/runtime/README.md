# CPython console entry point

`python.exe` is the unmodified x64 console entry point from the Python Software Foundation's [Python 3.12.10 NuGet package](https://www.nuget.org/packages/python/3.12.10). The file imports `python312.dll`; the installed Deadlock HUD 0.4.14 distribution supplies CPython 3.12.11, its standard library and Qt. The original PSF license is in `LICENSE.txt`.

To reproduce these two files, download [the package](https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg), verify SHA-256 `0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8`, then extract `tools/python.exe` and `tools/LICENSE.txt`. The console entry point has SHA-256 `4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a`.
