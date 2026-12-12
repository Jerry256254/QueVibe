# Releasing QueVibe

**Rule: every release carries the Fedora desktop RPM AND the Quest APK plus
SHA256SUMS.txt — even when only one of them changed.**

The `Release (RPM + APK)` workflow (`.github/workflows/release.yml`) enforces
this automatically: pushing a `v*` tag builds both artifacts from scratch
(RPM in a Fedora 44 container with vendored Python deps, APK via Gradle) and
attaches them together with checksums to the GitHub release.

## Steps for a release vX.Y.Z

1. Bump the version **everywhere, together**:
   - `VERSION` (single source for the RPM tarball)
   - `rpm/quevibe-desktop.spec` — `Version:        X.Y.Z`
   - `desktop/pyproject.toml` — `version = "X.Y.Z"`
   - `desktop/quevibe/__init__.py` — `__version__ = "X.Y.Z"`
   - `quest-android/app/build.gradle.kts` — `versionName "X.Y.Z"` and
     `versionCode` **+1** (Android requires increasing codes for reinstalls)
2. If the Quest client or desktop changed, update `dist/` from a local build
   (`./rpm/build.sh`) — optional; the release always rebuilds both anyway.
3. Commit, push, then tag:
   ```bash
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```
4. Watch Actions: "Release (RPM + APK)" builds both jobs and the `publish`
   job attaches `quevibe-desktop-X.Y.Z-*.rpm`, `QueVibe-Quest-X.Y.Z.apk`
   and `SHA256SUMS.txt` to the new release.
5. Write the release notes (what changed on each side).

## Local verification before tagging

```bash
./rpm/build.sh                       # RPM builds + deps resolve from official repos
gradle -p quest-android :app:assembleDebug   # APK builds
```
