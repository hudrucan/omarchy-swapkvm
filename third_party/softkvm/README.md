# SoftKVM helper

`logi_hidpp.py` comes from [SoftKVM](https://github.com/SeanTMill/SoftKVM)
and runs on the Mac to send the mouse and keyboard to Omarchy.

This copy reports switch failures through its exit status and retries a
ChangeHost lookup once when the device gives no reply. It restores any
pending temporary Karabiner changes before a switch, using recovery data
under `~/.local/state/swapkvm/`.

- Commit: [`34d0077`](https://github.com/SeanTMill/SoftKVM/blob/34d00774c1fba115e91ff8df7005e973d8efe5d3/logi_hidpp.py)
- License: MIT, see [LICENSE](LICENSE)
