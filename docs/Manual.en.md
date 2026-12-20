[日本語](Manual.md) | **English**

# S-OneImager user manual

S-OneImager lets a computer owner make a disk image with one button. The person preparing the USB drive sets the acquisition options. Only proceed with authorization.

## Making a copy

1. With Windows running, insert the supplied USB drive. Open `S-OneImager\S-OneImager.exe` on the drive and approve the Windows prompt.
2. Check the number and size of the disks. Press the large copy button once.
3. Leave the drive connected and the laptop lid open. Wait for copying **and verification** to finish.

| Result | What to do |
| --- | --- |
| Green | Close the window, safely remove the drive and hand it to the designated recipient. If encrypted regions were omitted, the message describes a disk copy rather than a full copy. |
| Yellow | Contact the person who supplied the drive. A region may be unreadable or the Windows disk may be missing. Follow the message before removing the drive. Keep the computer on if a decrypted volume is incomplete. |
| Red | **Leave the computer on and contact the person who supplied the drive.** A disk may be incomplete, or the app may have lost access to the destination. |

Closing the window during a copy asks for confirmation. If you stop, wait until the acquisition engine exits and the window closes before disconnecting the drive. The app requests a delay if Windows tries to shut down or sign out. Select the copyright line in the lower right to see the version and license.

## Preparing the USB drive

- Extract the complete `S-OneImager` folder, including `S-OneImager.exe` and `_internal`, to the drive. Output appears beside that folder in `OneImager_<computer>_<timestamp>`.
- Allow for the **full capacity** of all internal disks plus the size of BitLocker volumes. The app checks the maximum uncompressed size even when settings allow regions to be skipped.
- E01 segments are 4,095 MiB on FAT32 and 50 GiB on NTFS or exFAT.

## What is copied

Internal disks, including NVMe, SATA and RAID devices, are normally imaged sector by sector as `Disk<number>.E01`. The app uses Deflate compression, calculates MD5, SHA-1 and SHA-256 and reads the image back for verification.

The destination drive, other USB devices, removable SD cards, virtual disks, network disks and empty card readers are excluded. Memory is not acquired. The Windows disk is normally included even on eMMC. If it cannot be copied, check the yellow status and operation log.

### BitLocker

Unlocked volumes are saved first in decrypted form as `Disk<number>_<letter>_decrypted.E01`. By default the whole disk image also includes encrypted sectors, even when the available key cannot be confirmed. **The drive may contain both decrypted data and keys. Restrict access to it.**

The settings `bitlocker_unconfirmed` and `bitlocker_size_gb` in `org_settings.json` beside the executable control whether unconfirmed encrypted regions may be omitted. See section 9 of the [S-Imager manual](https://github.com/studio-msuic/S-Imager/blob/main/docs/Manual.en.md). With `auto` or `size`, omitted regions can result in numbered disk ranges and decrypted volume images in physical order. The log records sector ranges. These files do not constitute a complete sector copy. Invalid settings revert to full acquisition and are recorded with the settings file hash when available.

## Checks during acquisition

- The app must run from USB. Before writing, it checks the disk list, USB identity and capacity again. It checks every source before starting. If a check fails, contact the person who supplied the drive.
- The app checks the destination volume and physical drive before each disk, each result, the final summary and new output files. A drive letter alone is insufficient. A replacement drive will not receive the remaining files.
- If the operation log cannot be written, the app stops with a red result, even if verification finished. Existing images are retained. A failed disk can be followed by another disk if the destination is writable and has space. Safety failures, missing engine results or insufficient space stop further acquisition.
- Failure to calculate an image container hash produces a yellow warning unless container hashing was disabled with `verify_container_hashes` set to `false`. Settings and their SHA-256 come from a single read.
- Progress includes verification and may change as the BitLocker plan is resolved. The app prevents idle sleep, but closing the lid or pressing the power button can interrupt the USB connection. If Windows drive optimization is due within 24 hours or before estimated completion, the app pauses the scheduled task and restores it afterward.

## Files and privacy

| File | Contents |
| --- | --- |
| `操作記録.txt` | Start time, computer and user names, settings status and hash, disk selection, space checks, button presses, verification, read errors, skipped regions and final results. Key values are excluded from this log. |
| `Disk<number>.E01`, `.log.txt`, `.json` | Image segments and acquisition records. |
| `Disk<number>.bitlocker.txt` | BitLocker recovery information, when available. |
| `Disk<number>.<letter>.fvek` | Volume key saved only after validation on the computer. |

After copying, the app records hardware and BIOS identifiers, network interfaces, connections and running processes in acquisition logs. If online, it queries a time server to record clock drift. Keep all output secure. Never post these files to a public issue.

## Testing limitations

As of the documented tests, end-to-end acquisition from a USB drive on physical hardware had not been verified. This includes BitLocker recovery, consecutive physical disks, large-disk time estimates, eMMC, UFS, Thunderbolt NVMe, USB disconnection and shutdown delays.

Tests on December 18, 2026 used simulated disk lists for selection, capacity and FAT32 splitting, plus test images with the acquisition engine for verification, logging, failure handling, safe stopping and all three results. On December 5, 2026 the development PC identified an internal NVMe disk and refused to start from C:.

Before relying on a deployment, use a non-evidence test PC and a USB drive with sufficient space. Review included and excluded disks, verify that each E01 passes verification and compare the BitLocker plan with the actual output and recovery files.

[FAQ](FAQ.en.md) · [Back to downloads](../README.en.md)
