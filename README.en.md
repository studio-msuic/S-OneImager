**English** | [日本語](README.ja.md)

<picture><source media="(prefers-color-scheme: dark)" srcset="images/logo-dark.svg"><img src="images/logo.svg" width="168" alt="Studio MSUIC"></picture>

# S-OneImager

Run S-OneImager from a USB drive to copy the computer’s internal disks to that same drive with one click.

[![Download for Windows 64-bit](images/download-en.svg)](https://github.com/studio-msuic/S-OneImager/releases/download/v1.0.6/S-OneImager_v1.0.6_win64_20261221.7z)

**[Download the Windows 64-bit app (.7z)](https://github.com/studio-msuic/S-OneImager/releases/download/v1.0.6/S-OneImager_v1.0.6_win64_20261221.7z)** · v1.0.6 · 20261221 · 44.2 MB

[Release notes](https://github.com/studio-msuic/S-OneImager/releases/tag/v1.0.6) · [Changelog and SHA-256](CHANGELOG.md) · [Source code](source/)

Choose the **.7z** file for the application. GitHub’s “Download ZIP” and “Source code” archives contain public repository materials only.

## Getting started

1. Allow enough free space on the USB drive for the full capacity of all internal disks, plus the size of any BitLocker volumes.
2. Extract the archive and copy the entire **S-OneImager** folder to the USB drive. Open **S-OneImager.exe** from that drive.
3. Check the disk count and capacities. Press the copy button. Leave the drive connected through verification and follow the final on-screen instructions.

> Only copy systems you have permission to access. Secure the USB drive. It may contain personal data, decrypted files and recovery keys. See [testing limitations](docs/Manual.md#testing-limitations) before use.

[User manual](docs/Manual.md) · [FAQ](docs/FAQ.md)

![Start screen with example disk counts and capacities](images/screen-en.png)

## Report a bug

[GitHub Issues](https://github.com/studio-msuic/S-OneImager/issues/new/choose) (public, choose **Bug report**)

Keep names, serial numbers, passwords, recovery keys, case data and unedited logs out of reports. Redact sensitive details in screenshots.

## Distribution and licensing

This repository distributes the application, its documentation and its source code. The source code is in the [source](source/) folder, together with the S-Imager acquisition engine files that S-OneImager uses. The original software is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES.txt). The archive includes license texts in `licenses` and the other locations listed in the notices.
