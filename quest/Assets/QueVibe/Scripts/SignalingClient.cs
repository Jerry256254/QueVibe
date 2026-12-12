using System;
using System.Threading.Tasks;
using NativeWebSocket;
using Newtonsoft.Json.Linq;

namespace QueVibe
{
    /// <summary>
    /// WebSocket client for signaling with the desktop app (see docs/protocol.md).
    /// Forwards parsed JSON messages via the Message event.
    /// </summary>
    public class SignalingClient : IDisposable
    {
        public event Action<JObject> Message;
        public event Action Closed;

        private WebSocket ws;

        public bool IsOpen => ws != null && ws.State == WebSocketState.Open;

        public async Task ConnectAsync(string url)
        {
            ws = WebSocketFactory.Create(url);
            ws.OnOpen += () => Log("ws open: " + url);
            ws.OnMessage += bytes =>
            {
                var text = System.Text.Encoding.UTF8.GetString(bytes);
                try { Message?.Invoke(JObject.Parse(text)); }
                catch (Exception e) { Log("bad json: " + e.Message); }
            };
            ws.OnError += e => Log("ws error: " + e);
            ws.OnClose += code => Closed?.Invoke();
            await ws.Connect();
        }

        public Task SendAsync(JObject msg)
        {
            if (!IsOpen) return Task.CompletedTask;
            return ws.SendText(msg.ToString(Newtonsoft.Json.Formatting.None));
        }

        public async void Dispose()
        {
            if (ws != null)
            {
                try { await ws.Close(); } catch { /* ignore */ }
                ws = null;
            }
        }

        private static void Log(string s) => UnityEngine.Debug.Log("[QueVibe] " + s);
    }
}
