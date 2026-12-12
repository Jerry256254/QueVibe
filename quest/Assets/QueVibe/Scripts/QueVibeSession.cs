using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using Unity.WebRTC;
using UnityEngine;

namespace QueVibe
{
    public class StreamInfo
    {
        public string Id;
        public string Label;
        public int Width;
        public int Height;
    }

    /// <summary>
    /// WebRTC session with one PC: signaling over WebSocket, video received via
    /// Unity WebRTC. Each incoming video track = one window (panel).
    /// </summary>
    public class QueVibeSession : IDisposable
    {
        public event Action<List<StreamInfo>> StreamsChanged;
        public event Action<VideoStreamTrack, StreamInfo> TrackReceived;
        public event Action<string> StatusChanged;

        private readonly SignalingClient signaling = new SignalingClient();
        private RTCPeerConnection pc;
        private readonly List<StreamInfo> streams = new List<StreamInfo>();
        private int trackIndex;

        public PcInfo Pc { get; private set; }
        public bool Connected { get; private set; }

        public async Task ConnectAsync(PcInfo pc)
        {
            Pc = pc;
            Status("Connecting to " + pc.Host + "…");
            signaling.Message += OnMessage;
            signaling.Closed += () => { Connected = false; Status("Disconnected"); };
            await signaling.ConnectAsync($"ws://{pc.Host}:{pc.Port}/ws");
            await signaling.SendAsync(new JObject
            {
                ["type"] = "hello",
                ["name"] = "Quest/" + SystemInfo.deviceModel,
            });
            await signaling.SendAsync(new JObject { ["type"] = "connect" });
        }

        private async void OnMessage(JObject msg)
        {
            try
            {
                switch (msg["type"]?.ToString())
                {
                    case "welcome":
                    case "streams":
                        ParseStreams(msg["streams"] as JArray);
                        break;
                    case "offer":
                        await OnOffer(msg["sdp"]?.ToString());
                        break;
                    case "ice":
                        await OnRemoteIce(msg["candidate"] as JObject);
                        break;
                    case "pong": break;
                }
            }
            catch (Exception e)
            {
                Debug.LogWarning("[QueVibe] msg error: " + e);
            }
        }

        private void ParseStreams(JArray arr)
        {
            streams.Clear();
            if (arr != null)
                foreach (var s in arr)
                    streams.Add(new StreamInfo
                    {
                        Id = s["id"]?.ToString(),
                        Label = s["label"]?.ToString() ?? s["id"]?.ToString(),
                        Width = s["width"]?.Value<int>() ?? 1920,
                        Height = s["height"]?.Value<int>() ?? 1080,
                    });
            StreamsChanged?.Invoke(streams);
        }

        private async Task OnOffer(string sdp)
        {
            if (sdp == null) return;
            pc?.Dispose();
            pc = new RTCPeerConnection();
            trackIndex = 0;

            pc.OnIceCandidate = candidate =>
            {
                if (!string.IsNullOrEmpty(candidate.candidate))
                {
                    _ = signaling.SendAsync(new JObject
                    {
                        ["type"] = "ice",
                        ["candidate"] = new JObject
                        {
                            ["candidate"] = candidate.candidate,
                            ["sdpMid"] = candidate.sdpMid,
                            ["sdpMLineIndex"] = candidate.sdpMLineIndex,
                        },
                    });
                }
            };

            // recvonly transceiver for each expected stream
            foreach (var _ in streams)
            {
                pc.AddTransceiver(TrackKind.Video, new RTCRtpTransceiverInit
                {
                    direction = RTCRtpTransceiverDirection.RecvOnly,
                });
            }

            pc.OnTrack = e =>
            {
                if (e.Track is VideoStreamTrack video)
                {
                    var info = trackIndex < streams.Count ? streams[trackIndex] : null;
                    trackIndex++;
                    MainThreadDispatcher.Enqueue(() => TrackReceived?.Invoke(video, info));
                }
            };

            await pc.SetRemoteDescription(new RTCSessionDescription
            {
                type = RTCSdpType.Offer,
                sdp = sdp,
            });
            var answer = await pc.CreateAnswer();
            await pc.SetLocalDescription(answer);
            await signaling.SendAsync(new JObject
            {
                ["type"] = "answer",
                ["sdp"] = pc.LocalDescription.sdp,
            });
            Connected = true;
            Status("Connected — streams: " + streams.Count);
        }

        private async Task OnRemoteIce(JObject c)
        {
            if (pc == null || c == null) return;
            var init = new RTCIceCandidateInit
            {
                candidate = c["candidate"]?.ToString(),
                sdpMid = c["sdpMid"]?.ToString(),
                sdpMLineIndex = c["sdpMLineIndex"]?.Value<int>() ?? 0,
            };
            await pc.AddIceCandidate(init);
        }

        private void Status(string s)
        {
            Debug.Log("[QueVibe] " + s);
            MainThreadDispatcher.Enqueue(() => StatusChanged?.Invoke(s));
        }

        public void Dispose()
        {
            pc?.Dispose();
            pc = null;
            Connected = false;
            signaling.Dispose();
        }
    }

    /// <summary>Simple dispatcher: WebRTC callbacks run off the main thread.</summary>
    public static class MainThreadDispatcher
    {
        private static readonly Queue<Action> queue = new Queue<Action>();
        public static void Enqueue(Action a) { lock (queue) queue.Enqueue(a); }
        public static void Update()
        {
            lock (queue)
                while (queue.Count > 0)
                    queue.Dequeue().Invoke();
        }
    }
}
