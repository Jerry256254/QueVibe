using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace QueVibe
{
    /// <summary>
    /// Main scene: list of PCs found on the network (auto via mDNS); tapping one
    /// connects and opens panels (windows) for each of its monitors.
    /// </summary>
    public class PcListController : MonoBehaviour
    {
        [Header("References")]
        public DiscoveryService discovery;
        public QueVibeSession session;
        public Transform panelParent;       // where windows are spawned
        public GameObject panelPrefab;       // empty object with PanelWindow
        public Transform listContent;        // Scroll View content container
        public GameObject pcButtonPrefab;    // button prefab for the PC list
        public TextMeshProUGUI statusText;

        private readonly List<GameObject> spawnedPanels = new List<GameObject>();
        private readonly Dictionary<GameObject, PcInfo> buttonToPc = new Dictionary<GameObject, PcInfo>();

        private void Start()
        {
            if (discovery == null) discovery = FindObjectOfType<DiscoveryService>();
            session = new QueVibeSession();
            session.StreamsChanged += OnStreamsChanged;
            session.TrackReceived += OnTrackReceived;
            session.StatusChanged += s => { if (statusText) statusText.text = s; };

            discovery.PcsChanged += RebuildList;
            discovery.StartDiscovery();

            if (statusText) statusText.text = "Scanning for PCs… (_quevibe._tcp)";
        }

        private void RebuildList(List<PcInfo> pcs)
        {
            foreach (var kv in buttonToPc) if (kv.Key) Destroy(kv.Key);
            buttonToPc.Clear();

            foreach (var pc in pcs)
            {
                var btnObj = Instantiate(pcButtonPrefab, listContent);
                var btn = btnObj.GetComponent<Button>();
                var label = btnObj.GetComponentInChildren<TextMeshProUGUI>();
                if (label) label.text = pc.ToString();
                btn.onClick.AddListener(() => ConnectTo(pc));
                buttonToPc[btnObj] = pc;
            }

            if (statusText)
                statusText.text = pcs.Count == 0
                    ? "No PCs found — make sure QueVibe is running on a PC (LAN or Tailscale)."
                    : $"Found {pcs.Count} PC(s) — tap to connect";
        }

        private async void ConnectTo(PcInfo pc)
        {
            CloseAllPanels();
            if (statusText) statusText.text = "Connecting…";
            try { await session.ConnectAsync(pc); }
            catch (System.Exception e)
            {
                if (statusText) statusText.text = "Error: " + e.Message;
            }
        }

        private void OnStreamsChanged(List<StreamInfo> streams)
        {
            Debug.Log($"[QueVibe] streams: {streams.Count}");
        }

        private int panelCounter;

        private void OnTrackReceived(Unity.WebRTC.VideoStreamTrack track, StreamInfo info)
        {
            var obj = Instantiate(panelPrefab, panelParent);
            var panel = obj.GetComponent<PanelWindow>();
            string title = info != null ? info.Label : $"monitor-{panelCounter}";

            // place windows side by side in front of the user
            float x = (panelCounter % 3 - 1) * 1.8f;
            float y = 1.4f - (panelCounter / 3) * 1.0f;
            obj.transform.position = Camera.main.transform.position
                + Camera.main.transform.forward * 2.0f
                + new Vector3(x, y - 1.4f, 0);
            obj.transform.rotation = Quaternion.LookRotation(
                obj.transform.position - Camera.main.transform.position);

            panel.Setup(track, info, title);
            spawnedPanels.Add(obj);
            panelCounter++;
        }

        public void CloseAllPanels()
        {
            foreach (var p in spawnedPanels)
                if (p) p.GetComponent<PanelWindow>()?.Close();
            spawnedPanels.Clear();
            panelCounter = 0;
        }

        private void OnDestroy()
        {
            discovery?.StopDiscovery();
            session?.Dispose();
        }
    }
}
