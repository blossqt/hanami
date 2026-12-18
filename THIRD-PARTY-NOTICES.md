# Third-party software in Hanami

| Component | Licence | Use |
|-----------|---------|-----|
| Qt 6 / PySide6 | LGPL-3.0 | the window, the tray icon, drawing |

Qt and PySide6 are used unchanged, as the libraries in `_internal\`; their
source is at https://code.qt.io. Hanami's own Ed25519 check is plain Python,
written from RFC 8032.

## Hanami Sensors (`sensors\`)

The small service that reads the processor's temperature carries these, unchanged, as the DLLs in
`sensors\service\`:

| Component | Licence | Source |
|-----------|---------|--------|
| LibreHardwareMonitorLib 0.9.6 | MPL-2.0 | https://github.com/LibreHardwareMonitor/LibreHardwareMonitor |
| BlackSharp.Core 1.0.7 | MPL-2.0 | https://github.com/Blacktempel/BlackSharp |
| DiskInfoToolkit 1.1.2 | MPL-2.0 | https://github.com/Blacktempel/DiskInfoToolkit |
| RAMSPDToolkit-NDD 1.4.2 | MPL-2.0 | https://github.com/Blacktempel/RAMSPDToolkit |
| HidSharp 2.6.4 | Apache-2.0 | https://software.seekye.com/hidsharp |
| Mono.Posix.NETStandard 1.0.0 | MIT | https://github.com/mono/mono |
| System.Management, System.IO.Ports, System.CodeDom, System.Diagnostics.EventLog, System.ServiceProcess.ServiceController | MIT | https://github.com/dotnet/dotnet |

The MPL-2.0 components' source is at the addresses above; Hanami changes none of them. It reads
the temperature through PawnIO (https://pawnio.eu), which is installed separately.

## Noise suppression (`voice\`)

HanamiVoice.exe, the engine that takes the noise out of the microphone, is Hanami's own and is
built with this, unchanged, as source:

| Component | Licence | Source |
|-----------|---------|--------|
| faster-enhancer.c | MIT, Copyright (c) 2026 faster-enhancer.c contributors | `voice\faster-enhancer-LICENSE.txt`, `voice\faster-enhancer-NOTICE.txt` |
| FastEnhancer (the FastEnhancer-Medium model; `voice\fe.q8` holds its pretrained weights, fine-tuned and quantized) | MIT, Copyright (c) 2025 AHN Sung Hwan | https://github.com/aask1357/fastenhancer |

Their licence texts and notices are carried beside the engine, as `voice\faster-enhancer-LICENSE.txt`
and `voice\faster-enhancer-NOTICE.txt`.

The fine-tuning used VoiceBank-DEMAND (CC BY 4.0), the SKAID dataset (CC BY 4.0), Sony's Keyboard Sound
Dataset (MIT) and CC0 and CC BY 3.0 clips from FSD50K. Their credits, with every CC BY clip by name, are in
`voice\fe-training-data.txt`. No audio from them is included.

### VB-CABLE (`voice\vbcable\`)

VB-CABLE, the virtual audio cable noise suppression plays into, is a VB-Audio Software
application by Vincent Burel. Its origin is www.vb-cable.com. **VB-CABLE is donationware: all
participations are welcome** (https://vb-audio.com/Cable/).

Hanami carries the VB-CABLE driver pack (VBCABLE_Driver_Pack46.zip) as is, without any
modification, as VB-Audio's licensing terms allow (https://vb-audio.com/Services/licensing.htm),
and installs it only when asked to, from Settings > Noise suppression, with VB-Audio's own setup
(`VBCABLE_Setup_x64.exe`). VB-CABLE's own licence is in `voice\vbcable\readme.txt`. VB-CABLE is
Copyright (c) V. Burel 2010-2024, all rights reserved, and is not covered by Hanami's licence.

The apps Hanami installs carry their own notices.
