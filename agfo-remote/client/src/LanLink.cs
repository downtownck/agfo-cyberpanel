// AGFO Remote istemcisi - ayni agdaki iki bilgisayar arasinda dogrudan baglanti (ekran oturumu icin)
// Ekran sahibi oturum basinda yerel bir TCP portu acar; adreslerini, portu ve oturuma ozel anahtari
// sunucu (TLS) uzerinden izleyiciye bildirir. Izleyici bu adreslere dogrudan baglanabilirse ekran kareleri,
// fare/klavye ve kare onaylari bu yoldan gider; baglanamazsa ya da baglanti koparsa sunucu yolu surer.
// Her ileti AES-256 ile sifrelenir ve HMAC-SHA256 ile dogrulanir (anahtar yalnizca bu oturum icin).
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace AgfoRemote
{
    internal class LanLink
    {
        public const byte THello = 0, TFrame = 1, TJson = 2;
        const int MaxMsg = 32 * 1024 * 1024;

        readonly TcpClient tcp;
        readonly NetworkStream ns;
        readonly byte[] ek, mk;
        readonly byte sendDir, recvDir;
        readonly object wlock = new object();
        volatile bool alive = true;

        public event Action<byte, byte[]> Received;
        public event Action Closed;
        public bool Alive { get { return alive; } }
        public string Remote = "";

        LanLink(TcpClient c, byte[] key, bool host)
        {
            tcp = c; tcp.NoDelay = true;
            tcp.SendTimeout = 5000; // takilan baglantida yazma sonsuza dek beklemesin
            tcp.SendBufferSize = 1 << 20; tcp.ReceiveBufferSize = 1 << 20;
            ns = c.GetStream();
            using (SHA256 h = SHA256.Create())
            {
                ek = h.ComputeHash(Concat(key, Encoding.ASCII.GetBytes("agfo-e")));
                mk = h.ComputeHash(Concat(key, Encoding.ASCII.GetBytes("agfo-m")));
            }
            sendDir = host ? (byte)'H' : (byte)'V';
            recvDir = host ? (byte)'V' : (byte)'H';
            try { Remote = ((IPEndPoint)c.Client.RemoteEndPoint).Address.ToString(); } catch { }
        }

        static byte[] Concat(byte[] a, byte[] b) { byte[] r = new byte[a.Length + b.Length]; Buffer.BlockCopy(a, 0, r, 0, a.Length); Buffer.BlockCopy(b, 0, r, a.Length, b.Length); return r; }

        public static byte[] NewKey() { byte[] k = new byte[32]; using (RandomNumberGenerator r = RandomNumberGenerator.Create()) r.GetBytes(k); return k; }

        // Bu bilgisayarin yerel IPv4 adresleri (calisan, sanal olmayan kartlar)
        public static List<object> LocalIPs()
        {
            List<object> l = new List<object>();
            try
            {
                foreach (NetworkInterface ni in NetworkInterface.GetAllNetworkInterfaces())
                {
                    if (ni.OperationalStatus != OperationalStatus.Up) continue;
                    if (ni.NetworkInterfaceType == NetworkInterfaceType.Loopback || ni.NetworkInterfaceType == NetworkInterfaceType.Tunnel) continue;
                    string d = (ni.Description + " " + ni.Name).ToLowerInvariant();
                    if (d.Contains("virtual") || d.Contains("vmware") || d.Contains("hyper-v") || d.Contains("vethernet") || d.Contains("wsl")) continue;
                    foreach (UnicastIPAddressInformation a in ni.GetIPProperties().UnicastAddresses)
                    {
                        if (a.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                        string s = a.Address.ToString();
                        if (s.StartsWith("169.254.") || s.StartsWith("127.")) continue;
                        l.Add(s);
                    }
                }
            }
            catch { }
            return l;
        }

        // ---------------- gonderme / alma ----------------
        public bool Send(byte type, byte[] data)
        {
            if (!alive) return false;
            try
            {
                byte[] plain = new byte[data.Length + 1];
                plain[0] = type; Buffer.BlockCopy(data, 0, plain, 1, data.Length);
                byte[] iv = new byte[16];
                using (RandomNumberGenerator r = RandomNumberGenerator.Create()) r.GetBytes(iv);
                byte[] cipher;
                using (AesCryptoServiceProvider aes = new AesCryptoServiceProvider())
                {
                    aes.Key = ek; aes.IV = iv; aes.Mode = CipherMode.CBC; aes.Padding = PaddingMode.PKCS7;
                    using (ICryptoTransform t = aes.CreateEncryptor()) cipher = t.TransformFinalBlock(plain, 0, plain.Length);
                }
                byte[] mac = Mac(sendDir, iv, cipher);
                byte[] msg = new byte[4 + 16 + cipher.Length + 32];
                int len = msg.Length - 4;
                msg[0] = (byte)(len >> 24); msg[1] = (byte)(len >> 16); msg[2] = (byte)(len >> 8); msg[3] = (byte)len;
                Buffer.BlockCopy(iv, 0, msg, 4, 16);
                Buffer.BlockCopy(cipher, 0, msg, 20, cipher.Length);
                Buffer.BlockCopy(mac, 0, msg, 20 + cipher.Length, 32);
                lock (wlock) ns.Write(msg, 0, msg.Length);
                return true;
            }
            catch { Close(); return false; }
        }

        public bool SendJson(Dictionary<string, object> m) { return Send(TJson, Encoding.UTF8.GetBytes(Json.Write(m))); }

        byte[] Mac(byte dir, byte[] iv, byte[] cipher)
        {
            using (HMACSHA256 h = new HMACSHA256(mk))
            {
                h.TransformBlock(new byte[] { dir }, 0, 1, null, 0);
                h.TransformBlock(iv, 0, iv.Length, null, 0);
                h.TransformFinalBlock(cipher, 0, cipher.Length);
                return h.Hash;
            }
        }

        void ReadFull(byte[] b, int n)
        {
            int got = 0;
            while (got < n) { int r = ns.Read(b, got, n - got); if (r <= 0) throw new IOException("kapandi"); got += r; }
        }

        // Dogrulanmis ve cozulmus ileti: [tur][veri]
        byte[] ReadMsg()
        {
            byte[] h = new byte[4]; ReadFull(h, 4);
            int len = (h[0] << 24) | (h[1] << 16) | (h[2] << 8) | h[3];
            if (len < 16 + 16 + 32 || len > MaxMsg) throw new IOException("bozuk ileti");
            byte[] body = new byte[len]; ReadFull(body, len);
            byte[] iv = new byte[16]; Buffer.BlockCopy(body, 0, iv, 0, 16);
            byte[] cipher = new byte[len - 48]; Buffer.BlockCopy(body, 16, cipher, 0, cipher.Length);
            byte[] mac = Mac(recvDir, iv, cipher);
            int diff = 0; for (int i = 0; i < 32; i++) diff |= mac[i] ^ body[16 + cipher.Length + i];
            if (diff != 0) throw new IOException("dogrulanamadi");
            using (AesCryptoServiceProvider aes = new AesCryptoServiceProvider())
            {
                aes.Key = ek; aes.IV = iv; aes.Mode = CipherMode.CBC; aes.Padding = PaddingMode.PKCS7;
                using (ICryptoTransform t = aes.CreateDecryptor()) return t.TransformFinalBlock(cipher, 0, cipher.Length);
            }
        }

        void StartReader()
        {
            Thread t = new Thread(delegate ()
            {
                try
                {
                    while (alive)
                    {
                        byte[] p = ReadMsg();
                        byte[] d = new byte[p.Length - 1]; Buffer.BlockCopy(p, 1, d, 0, d.Length);
                        if (Received != null) Received(p[0], d);
                    }
                }
                catch { }
                Close();
            });
            t.IsBackground = true; t.Start();
        }

        public void Close()
        {
            if (!alive) return;
            alive = false;
            try { tcp.Close(); } catch { }
            if (Closed != null) { try { Closed(); } catch { } }
        }

        // ---------------- ekran sahibi: dinle ----------------
        public static TcpListener Listen(out int port)
        {
            TcpListener l = new TcpListener(IPAddress.Any, 0);
            l.Start();
            port = ((IPEndPoint)l.LocalEndpoint).Port;
            return l;
        }

        // Ilk dogru selamlasan baglanti onLink'e verilir (sonrakiler reddedilir)
        public static void AcceptLoop(TcpListener l, byte[] key, Action<LanLink> onLink)
        {
            int taken = 0;
            Thread t = new Thread(delegate ()
            {
                while (true)
                {
                    TcpClient c;
                    try { c = l.AcceptTcpClient(); } catch { return; }
                    TcpClient cc = c;
                    Thread h = new Thread(delegate ()
                    {
                        LanLink k = null;
                        try
                        {
                            cc.ReceiveTimeout = 4000;
                            k = new LanLink(cc, key, true);
                            byte[] p = k.ReadMsg();
                            if (p.Length < 1 || p[0] != THello || Interlocked.CompareExchange(ref taken, 1, 0) != 0) { k.Close(); return; }
                            cc.ReceiveTimeout = 0;
                            k.Send(THello, Encoding.ASCII.GetBytes("ok"));
                            onLink(k);
                            k.StartReader();
                        }
                        catch { try { if (k != null) k.Close(); else cc.Close(); } catch { } }
                    });
                    h.IsBackground = true; h.Start();
                }
            });
            t.IsBackground = true; t.Start();
        }

        // ---------------- izleyici: baglan ----------------
        // Butun adresler ayni anda denenir; ilk selamlasan kazanir.
        public static void Connect(List<string> ips, int port, byte[] key, Action<LanLink> onLink)
        {
            int won = 0;
            foreach (string ip in ips)
            {
                string addr = ip;
                Thread t = new Thread(delegate ()
                {
                    TcpClient c = new TcpClient();
                    LanLink k = null;
                    try
                    {
                        IAsyncResult ar = c.BeginConnect(addr, port, null, null);
                        if (!ar.AsyncWaitHandle.WaitOne(1500) || !c.Connected) { c.Close(); return; }
                        c.EndConnect(ar);
                        c.ReceiveTimeout = 4000;
                        k = new LanLink(c, key, false);
                        k.Send(THello, Encoding.ASCII.GetBytes("selam"));
                        byte[] p = k.ReadMsg();
                        if (p.Length < 1 || p[0] != THello || Interlocked.CompareExchange(ref won, 1, 0) != 0) { k.Close(); return; }
                        c.ReceiveTimeout = 0;
                        onLink(k);
                        k.StartReader();
                    }
                    catch { try { if (k != null) k.Close(); else c.Close(); } catch { } }
                });
                t.IsBackground = true; t.Start();
            }
        }
    }
}
