# Pepper for Linux

[Install Pepper](https://peppermessenger.com/get/linux) · [Releases](https://github.com/friendlyventures/pepper-linux/releases) · [Source](https://github.com/friendlyventures/pepper)

This repository distributes Pepper Messenger for x86-64 Linux. Release assets include a portable AppImage and a Debian package. The signed beta APT repository serves the same Debian package under the name `pepper-messenger`.

The archive signing key fingerprint is `98BC 8F3C 00BD 7B20 68CB D93F 9800 BA65 851C D76F`. Follow the installation page to verify the key and restrict its use to this repository.

## Release procedure

Use the [Linux repository instructions](https://github.com/friendlyventures/pepper/blob/main/apps/desktop/linux/repository/README.md) to prepare, sign separately and verify the complete Pages directory against the exact release artifacts. Include the previous published package when updating. CI uses no signing credentials.

1. Configure Pages to deploy from GitHub Actions. Restrict the `github-pages` environment to the protected `main` branch. Bootstrap the repository with this README before enabling the workflow.
2. Run the following on the verified files with Python 3.11+ and gpgv. Keep `pages` and `out` outside Git. The second directory should contain only the two current installers before pinning. Substitute the actual version. For updates append `--previous 1.1.1` using the previous release number.

   ```sh
   python3 pages.py pin 1.1.1 ../pages ../out
   ```

3. Review `release.json` against the signing record. Upload the six files in `../out` as assets on the release tagged `v1.1.1`, substituting the correct version. Include both installers, the binary public key, SHA256SUMS, SHA256SUMS.asc and pepper-apt-indexes.tar.gz. Verify the uploaded bytes before publishing the release. Keep previous tagged assets available.
4. From a fresh checkout with the reviewed lock file, run `python3 pages.py assemble` to test the public downloads. For an offline rehearsal, run `python3 pages.py assemble --local ../assets` with those same files and the previous .deb if applicable. Compare `public/` to the verified Pages tree. Assembly requires an empty destination path.
5. Land the reviewed lock and publisher files on main. The workflow downloads the pinned files from this repository, checks digests, validates the signed inventory, adds a static landing page and deploys the result. Confirm the live key, signatures, package digests and a clean APT install before advertising downloads. Renew the signed index within 90 days, using a new version for new binaries. Revert the lock to the prior verified release if deployment fails and its index remains valid.
