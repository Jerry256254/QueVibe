Name:           quevibe-desktop
Version:        0.1.0
Release:        3%{?dist}
Summary:        Stream GNOME screens to a Meta Quest (QueVibe)
License:        MIT
URL:            https://github.com/Jerry256254/QueVibe
Source0:        %{name}-%{version}.tar.gz
# No debuginfo: the vendored wheels ship prebuilt, build-id-less bundled libs
%global debug_package %{nil}
# Vendored wheels carry their own bundled libs (hashed sonames) — they resolve
# via RPATH inside the package, so keep them out of dependency generation.
%global __requires_exclude_from ^%{_datadir}/quevibe-desktop/vendor/
%global __provides_exclude_from ^%{_datadir}/quevibe-desktop/vendor/
# NOTE: build with rpm/build.sh — it vendors the Python deps (aiortc/av/…)
# into the tarball so that all runtime Requires come from official Fedora
# repos only and `dnf install` resolves the whole transaction by itself.
Requires:       python3-gobject gtk4 libadwaita pipewire pipewire-gstreamer gstreamer1-plugins-base gstreamer1-plugins-good avahi avahi-tools python3-aiohttp python3-numpy
Recommends:     tailscale

%description
QueVibe desktop captures monitors of a GNOME (Wayland) session via
xdg-desktop-portal/PipeWire and streams them as WebRTC video to a Meta Quest,
where each monitor appears as a floating window. Works over LAN or remotely
via Tailscale. PCs running this app are discoverable via mDNS (_quevibe._tcp).
The aiortc/av Python stack is vendored inside the package, so the only
dependencies are packages from official Fedora repositories.

%prep
%setup -q

%build
# pure Python + vendored wheels — nothing to compile

%install
mkdir -p %{buildroot}%{_datadir}/quevibe-desktop
cp -a quevibe %{buildroot}%{_datadir}/quevibe-desktop/
cp -a vendor %{buildroot}%{_datadir}/quevibe-desktop/vendor
mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/quevibe-desktop <<'EOF'
#!/bin/sh
PYTHONPATH="/usr/share/quevibe-desktop:/usr/share/quevibe-desktop/vendor" \
    exec python3 -m quevibe "$@"
EOF
chmod 0755 %{buildroot}%{_bindir}/quevibe-desktop
mkdir -p %{buildroot}%{_datadir}/applications
install -m0644 quevibe-desktop.desktop \
    %{buildroot}%{_datadir}/applications/com.quevibe.Desktop.desktop

%files
%{_datadir}/quevibe-desktop/
%{_bindir}/quevibe-desktop
%{_datadir}/applications/com.quevibe.Desktop.desktop
