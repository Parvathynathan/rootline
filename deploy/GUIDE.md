# Installing Rootline @VERSION@

Rootline runs on one computer in your network. People open it in a browser. It only reads from your machines and never sends them commands.

## What you need

| | |
|---|---|
| Computer | A 64-bit Intel or AMD server or PC that stays on. 4 processor cores, 8 GB memory, 50 GB free disk |
| System | A Linux server such as Ubuntu 24.04 (recommended), or Windows 10 or 11 |
| Docker | **Linux:** Docker Engine, from https://docs.docker.com/engine/install/. **Windows:** Docker Desktop, from https://docs.docker.com/desktop/setup/install/windows-install/. Larger companies need a paid Docker Desktop plan, so check its terms |
| Network | The computer must reach your machines. Its address should be fixed |

Use Linux if you can. On Windows, Docker Desktop starts only after someone signs in, so nothing is watched after a restart until then. Turn on **Start Docker Desktop when you sign in** in its settings.

No internet connection is needed once Docker is installed. Everything else is in the package.

## Install

**Linux.** Copy the zip file to the server, then:

```
unzip rootline-@VERSION@.zip
cd rootline-@VERSION@
sudo ./install.sh
```

**Windows.** Start Docker Desktop. Right-click the zip file, choose **Extract All**, open the new folder and double-click **Install.cmd**. If Windows shows a warning about an unknown publisher, check that the file came from your supplier, then choose **More info** and **Run anyway**.

The installer asks how people will open Rootline. Press Enter to accept the usual choice. It then shows a **setup link**. Open the link, enter your organization, and choose the administrator's email and password.

## Remove the browser warning

On your own network, Rootline makes its own certificate, and browsers warn until a computer trusts it. The installer saves the file `rootline-certificate.crt`. Install it on each computer that will use Rootline:

- **Windows:** double-click the file, then **Install Certificate**, **Local Machine**, **Place all certificates in the following store**, **Browse**, **Trusted Root Certification Authorities**. An IT team can send it to all computers with Group Policy.
- **Mac:** double-click the file to add it to Keychain Access, open it there, and set **Trust** to **Always Trust**.
- **Android:** Settings, search for "CA certificate", and install the file.
- **iPhone:** open the file, install the profile under Settings, then turn it on under General, About, Certificate Trust Settings.
- **Firefox** may keep its own list: Settings, Privacy & Security, View Certificates, Authorities, Import.

Give people the file itself, on a USB stick or a shared folder. The file is not secret, but only install one that you know came from your own server.

If people use a name such as `server01`, your network must know that name. If it does not open, use the IP address.

You do not need this step with a public address (choice 2) or your IT team's certificate (choice 3).

## Update

Unpack the new package and run its installer, exactly as the first time. It:

1. checks that the package is complete,
2. makes a backup,
3. starts the new version,
4. goes back to the old version and the old data by itself if the new one does not start.

Rootline is unavailable for a few minutes. Machines are not watched during that time. Your settings, passwords and address stay.

## Backups

A backup is made every day, and the last 14 are kept. They are in `/opt/rootline/backups` on Linux and in the `Rootline\backups` folder of your user folder on Windows.

**Copy them to another computer.** A backup on the same disk is lost with the disk. To save straight to another disk or network drive, set `BACKUP_FOLDER` in `config/rootline.env` and run `rootline start`.

**Keep them private.** Each one holds your data and the keys that unlock stored passwords.

To go back to a backup:

```
sudo rootline backups
sudo rootline restore 2026-01-31_020000_daily
```

To move to a new computer, install Rootline there, copy one backup folder into its `backups` folder, and restore it. Computers that trusted the old server's certificate trust the new one too. Email settings are not carried over: copy those lines from the `rootline.env` file in the backup.

## Everyday commands

On Linux, put `sudo` in front. On Windows, open the `Rootline` folder in your user folder, click the address bar, type `cmd`, press Enter, and type the commands there.

| Command | What it does |
|---|---|
| `rootline status` | Is everything running, which version, latest backups |
| `rootline link` | Show the address, and the setup link if setup is not finished |
| `rootline address` | Change the name or address people use |
| `rootline backup` | Make a backup now |
| `rootline password name@company.com` | Set a new password for someone who is locked out |
| `rootline restart` | Needed after a change in `config/rootline.env`, such as email settings |
| `rootline support` | Save the program's logs in one file for your supplier |
| `rootline uninstall` | Remove the program. Data and backups stay |

## If something goes wrong

- **The page does not open on another computer.** Allow port 443 through the firewall of the server. Check that you use an address that you gave the installer. To add one, run `rootline address`.
- **"Docker is not running."** Start Docker Desktop, or on Linux run `sudo systemctl enable --now docker`.
- **The installer uses port 8443.** Another program, such as IIS, already uses 80 or 443. Rootline works on 8443; use the full address that the installer shows.
- **Anything else.** Run `rootline support` and send the file to your supplier. Look through it first: it can contain device names and addresses.

## Safety

- Do not open this server, or any machine controller, to the internet. For access from outside, use your company's VPN.
- Rootline supplements protective relays, interlocks and safety systems. It does not replace any of them.
