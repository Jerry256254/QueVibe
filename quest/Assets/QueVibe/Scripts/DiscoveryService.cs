using System;
using System.Collections.Generic;
using System.Text;
using UnityEngine;

namespace QueVibe
{
    /// <summary>A PC found on the network via mDNS (_quevibe._tcp).</summary>
    public class PcInfo
    {
        public string Name = "PC";
        public string LanIp = "";
        public string TsIp = "";      // Tailscale IP (100.x.y.z), may be empty
        public int Port = 8765;
        public int Monitors = 1;

        /// <summary>Prefer the Tailscale IP (works remotely), otherwise LAN.</summary>
        public string Host => !string.IsNullOrEmpty(TsIp) ? TsIp : LanIp;

        public override string ToString() => $"{Name}  ({Host}:{Port}, {Monitors} mon.)";
    }

    /// <summary>
    /// Browses the network via Android NsdManager (mDNS) and keeps the current
    /// list of PCs running QueVibe desktop. Works on LAN and over Tailscale.
    /// </summary>
    public class DiscoveryService : MonoBehaviour
    {
        public const string ServiceType = "_quevibe._tcp";
        public const int NsdProtocolDnsSd = 1; // NsdManager.PROTOCOL_DNS_SD

        public event Action<List<PcInfo>> PcsChanged;

        private AndroidJavaObject nsd;
        private NsdListener listener;
        private readonly Dictionary<string, PcInfo> pcs = new Dictionary<string, PcInfo>();
        private bool discovering;

        private class NsdListener : AndroidJavaProxy
        {
            private readonly DiscoveryService parent;
            public NsdListener(DiscoveryService parent)
                : base("android.net.nsd.NsdManager$DiscoveryListener")
            {
                this.parent = parent;
            }

            // DiscoveryListener callbacks (called by Android on the main thread)
            private void onDiscoveryStarted(string serviceType) { }
            private void onDiscoveryStopped(string serviceType) { }
            private void onStartDiscoveryFailed(string serviceType, int errorCode)
            {
                Debug.LogWarning($"[QueVibe] mDNS start failed: {errorCode}");
            }
            private void onStopDiscoveryFailed(string serviceType, int errorCode) { }

            private void onServiceFound(AndroidJavaObject serviceInfo)
            {
                parent.Resolve(serviceInfo);
            }

            private void onServiceLost(AndroidJavaObject serviceInfo)
            {
                parent.Remove(serviceInfo.Call<string>("getServiceName"));
            }

            private void onServiceResolved(AndroidJavaObject serviceInfo)
            {
                parent.AddResolved(serviceInfo);
            }
        }

        private void Start()
        {
            if (Application.platform != RuntimePlatform.Android)
            {
                Debug.Log("[QueVibe] Discovery only runs on the Quest (Android).");
                return;
            }
            var unityPlayer = new AndroidJavaClass("com.unity3d.player.UnityPlayer");
            var activity = unityPlayer.GetStatic<AndroidJavaObject>("currentActivity");
            nsd = activity.Call<AndroidJavaObject>("getSystemService", "servicediscovery");
            listener = new NsdListener(this);
        }

        public void StartDiscovery()
        {
            if (discovering || nsd == null) return;
            discovering = true;
            nsd.Call("discoverServices", ServiceType, NsdProtocolDnsSd, listener);
            Debug.Log("[QueVibe] mDNS discovery started: " + ServiceType);
        }

        public void StopDiscovery()
        {
            if (!discovering || nsd == null) return;
            discovering = false;
            nsd.Call("stopServiceDiscovery", listener);
        }

        private void Resolve(AndroidJavaObject serviceInfo)
        {
            try { nsd.Call("resolveService", serviceInfo, listener); }
            catch (Exception e) { Debug.LogWarning("[QueVibe] resolve: " + e.Message); }
        }

        private void AddResolved(AndroidJavaObject info)
        {
            try
            {
                var pc = new PcInfo
                {
                    Name = info.Call<string>("getServiceName"),
                    Port = info.Call<int>("getPort"),
                };
                var host = info.Call<AndroidJavaObject>("getHost");
                if (host != null) pc.LanIp = host.Call<string>("getHostAddress");

                // TXT records: name, monitors, lan_ip, ts_ip
                var attrs = info.Call<AndroidJavaObject>("getAttributes"); // byte[][]
                if (attrs != null)
                {
                    int len = attrs.Call<int>("length");
                    for (int i = 0; i < len; i++)
                    {
                        var bytes = attrs.Call<byte[]>("get", i);
                        if (bytes == null) continue;
                        var kv = Encoding.UTF8.GetString(bytes).Split(new[] { '=' }, 2);
                        if (kv.Length != 2) continue;
                        switch (kv[0])
                        {
                            case "name": pc.Name = kv[1]; break;
                            case "monitors": int.TryParse(kv[1], out pc.Monitors); break;
                            case "lan_ip": pc.LanIp = kv[1]; break;
                            case "ts_ip": pc.TsIp = kv[1]; break;
                        }
                    }
                }
                pcs[pc.Name + pc.Host + pc.Port] = pc;
                NotifyChanged();
                Debug.Log("[QueVibe] found PC: " + pc);
            }
            catch (Exception e) { Debug.LogWarning("[QueVibe] parse service: " + e.Message); }
        }

        private void Remove(string serviceName)
        {
            pcs.Remove(serviceName);
            NotifyChanged();
        }

        private void NotifyChanged()
        {
            PcsChanged?.Invoke(new List<PcInfo>(pcs.Values));
        }

        public List<PcInfo> Current => new List<PcInfo>(pcs.Values);

        private void OnDestroy() => StopDiscovery();
    }
}
