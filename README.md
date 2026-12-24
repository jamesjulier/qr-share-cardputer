<p align="center"><img src="packaging/icon.png" width="120" alt="QR Share logo"></p>
<h1 align="center">QR Share</h1>
<p align="center">Open your M5Stack CardputerZero's files on your phone by scanning a QR code.</p>

<p align="center"><img src="docs/screen.png" width="480" alt="QR Share on the CardputerZero: a QR code beside the Wi-Fi name, address and password"></p>

There is no phone app to install. Open QR Share on the CardputerZero, scan the code, and your files
open in the phone's browser.

## What you can do

- Look through folders, with thumbnails for photos
- View photos and save them to your phone, one at a time or several as a zip
- Play or download other files
- Send files from your phone to the CardputerZero
- See the photos from all your camera apps on one page, newest first

## Use it

1. Put the phone and the CardputerZero on the same network.
2. Open **QR Share** in the launcher.
3. Scan the code. If you can't scan it, type the address and password shown beside it.
4. To open your photos directly, press **P** before scanning. Press **P** again to go back to all files.
5. Press **Esc** to close the app and stop sharing.

The photos page shows pictures saved anywhere inside the `Pictures` folder. On an iPhone, a zip is
saved to the Files app: tap it there to unpack it.

If the page does not load, the phone is probably on a different network. Some routers also keep guest
or smart-home Wi-Fi separate from everything else.

## Privacy and safety

- Files are shared only while the app is open. Sharing also stops after 10 minutes without use, and any key starts it again with a new password.
- Each launch makes a new random password, which is inside the QR code. Anyone who can see the screen can use it.
- Only the home folder is shown. Hidden files and folders, such as `.ssh`, are never shown.
- Nothing can be deleted or overwritten from the phone. A file sent with a name already in use gets a number added.
- The app contacts no outside service.
- **The connection is plain HTTP, not encrypted.** Use it on a network you trust, not on public Wi-Fi.

## Install

Run this on the CardputerZero:

```sh
sudo apt install git python3-pil python3-qrcode python3-evdev python3-numpy fonts-dejavu-core
git clone https://github.com/CardputerZero/AppBuilder.git
git clone https://github.com/jamesjulier/qr-share-cardputer.git
AppBuilder/scripts/pack-deb.sh qr-share-cardputer --output-dir .
sudo apt install ./qr-share_*_arm64.deb
```

If QR Share is not in the launcher afterwards, restart the CardputerZero.

To remove it: `sudo apt remove qr-share`

## Development

The whole app is one Python file, `qr-share.py`. The tests need only Python 3 on macOS or Linux:

```sh
python3 test_qr_share.py
```

On the CardputerZero, `python3 qr-share.py --preview screen.png` draws the screen to a picture. That
picture holds your real network name and address, so check it before sharing it.

## Licence

[MIT](LICENSE)
