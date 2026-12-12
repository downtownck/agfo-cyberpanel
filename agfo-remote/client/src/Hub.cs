// AGFO Remote istemcisi - hub baglantisi (WebSocket, otomatik yeniden baglanma)
using System;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace AgfoRemote
{
    internal class Hub
    {
        public event Action<Dictionary<string, object>> Message;
        public event Action<byte[]> Binary;
        public event Action<bool, string> State;

        readonly Config cfg;
        readonly SynchronizationContext ui;
        readonly SemaphoreSlim sendLock = new SemaphoreSlim(1, 1);
        ClientWebSocket ws;
        CancellationTokenSource cts;

        public Hub(Config c) { cfg = c; ui = SynchronizationContext.Current; }

        public bool Connected { get { ClientWebSocket w = ws; return w != null && w.State == WebSocketState.Open; } }

        public void Start()
        {
            cts = new CancellationTokenSource();
            CancellationToken ct = cts.Token;
            Task.Run(() => Loop(ct));
        }

        public void Stop()
        {
            if (cts != null) cts.Cancel();
            try { if (ws != null) ws.Abort(); } catch { }
        }

        // Dogrudan baglanti (web sunucusunu atlar): sunucu "welcome" ile bildirir, burada hatirlanir.
        // Iki kez baglanamazsa 10 dk normal yol kullanilir.
        string direct;
        int directFails;
        DateTime directSkipUntil = DateTime.MinValue;
        static string DirectFile { get { return System.IO.Path.Combine(Config.Dir, "hub-dogrudan.txt"); } }
        public string Via { get; private set; }

        public void SetDirect(string url)
        {
            url = (url ?? "").Trim();
            if (url.Length > 0 && !url.StartsWith("wss://", StringComparison.OrdinalIgnoreCase)) return;
            if (url == (direct ?? "")) return;
            direct = url.Length > 0 ? url : null;
            try { if (direct != null) File.WriteAllText(DirectFile, direct); else if (File.Exists(DirectFile)) File.Delete(DirectFile); } catch { }
        }

        async Task Loop(CancellationToken ct)
        {
            int delay = 2;
            try { string d = File.ReadAllText(DirectFile).Trim(); if (d.StartsWith("wss://")) direct = d; } catch { }
            while (!ct.IsCancellationRequested)
            {
                string err = null;
                bool useDirect = direct != null && DateTime.UtcNow > directSkipUntil;
                try
                {
                    ws = new ClientWebSocket();
                    ws.Options.KeepAliveInterval = TimeSpan.FromSeconds(20);
                    if (useDirect)
                    {
                        using (CancellationTokenSource to = CancellationTokenSource.CreateLinkedTokenSource(ct))
                        {
                            to.CancelAfter(6000);
                            bool okD = false;
                            try { await ws.ConnectAsync(new Uri(direct), to.Token); okD = true; }
                            catch (Exception) { if (ct.IsCancellationRequested) throw; }
                            if (okD) { directFails = 0; Via = "dogrudan"; }
                            else
                            {
                                try { ws.Dispose(); } catch { }
                                ws = new ClientWebSocket();
                                ws.Options.KeepAliveInterval = TimeSpan.FromSeconds(20);
                                await ws.ConnectAsync(new Uri(cfg.Server), ct); Via = "web";
                                // yalnizca web yolu calisirken dogrudan yol tutmuyorsa sayilir (sunucu yeniden baslarken degil)
                                if (++directFails >= 2) { directSkipUntil = DateTime.UtcNow.AddMinutes(10); directFails = 0; }
                            }
                        }
                    }
                    else { await ws.ConnectAsync(new Uri(cfg.Server), ct); Via = "web"; }
                    Post(delegate { if (State != null) State(true, ""); });
                    await SendJson(Json.Make("t", "hello", "key", cfg.Key, "mid", cfg.Id, "name", cfg.DeviceName ?? "",
                        "host", Environment.MachineName, "user", Environment.UserName, "ver", Program.Version, "mx", true, "sec", cfg.Secret ?? ""));
                    delay = 2;
                    await Receive(ct);
                }
                catch (Exception ex) { err = ex.Message; }
                try { ws.Dispose(); } catch { }
                if (ct.IsCancellationRequested) break;
                string msg = err ?? "bağlantı koptu";
                Post(delegate { if (State != null) State(false, msg); });
                try { await Task.Delay(TimeSpan.FromSeconds(delay), ct); } catch { break; }
                delay = Math.Min(delay * 2, 30);
            }
        }

        async Task Receive(CancellationToken ct)
        {
            byte[] buf = new byte[64 * 1024];
            MemoryStream ms = new MemoryStream();
            while (ws.State == WebSocketState.Open)
            {
                WebSocketReceiveResult r = await ws.ReceiveAsync(new ArraySegment<byte>(buf), ct);
                if (r.MessageType == WebSocketMessageType.Close) break;
                ms.Write(buf, 0, r.Count);
                if (!r.EndOfMessage) continue;
                byte[] data = ms.ToArray();
                ms.SetLength(0);
                if (r.MessageType == WebSocketMessageType.Binary)
                {
                    Post(delegate { if (Binary != null) Binary(data); });
                }
                else
                {
                    Dictionary<string, object> m = Json.Parse(Encoding.UTF8.GetString(data));
                    if (m != null) Post(delegate { if (Message != null) Message(m); });
                }
            }
        }

        public Task SendJson(object o) { return SendRaw(Encoding.UTF8.GetBytes(Json.Write(o)), WebSocketMessageType.Text); }
        public Task SendBinary(byte[] b) { return SendRaw(b, WebSocketMessageType.Binary); }

        async Task SendRaw(byte[] b, WebSocketMessageType t)
        {
            await sendLock.WaitAsync();
            try
            {
                ClientWebSocket w = ws;
                if (w != null && w.State == WebSocketState.Open)
                    await w.SendAsync(new ArraySegment<byte>(b), t, true, CancellationToken.None);
            }
            catch { }
            finally { sendLock.Release(); }
        }

        void Post(SendOrPostCallback a) { if (ui != null) ui.Post(a, null); else a(null); }
    }
}
