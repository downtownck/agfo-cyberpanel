// AGFO Remote istemcisi - izinli oturumlarin karsi bilgisayar tarafi: dosya erisimi ve komut satiri
// Her ikisi de ekran paylasimindaki gibi ust bilgi cubugu gosterir ve "Bitir" ile kapanir.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;

namespace AgfoRemote
{
    // Karsi bilgisayar (izin veren) tarafindaki oturum
    internal interface IHostSession
    {
        void Start();
        void Stop();
        void OnMessage(Dictionary<string, object> m);
    }

    // Izleyen taraftaki oturum penceresi
    internal interface ISessionView
    {
        void CloseByServer(string reason);
        void OnReply(Dictionary<string, object> m);
        void OnFrame(byte[] data);
    }

    internal class FileHost : IHostSession
    {
        readonly Hub hub;
        readonly string peer;
        BannerForm banner;
        Transfers tx;

        readonly bool showBanner;
        readonly ClipSync clip;

        public FileHost(Hub h, string peerName) : this(h, peerName, true, null) { }
        // Ekran oturumu icinde: bilgi cubugu ekran oturumunun; pano dosyalari da bu aktarimla gelir/gider
        public FileHost(Hub h, string peerName, bool banner, ClipSync clipSync) { hub = h; peer = peerName; showBanner = banner; clip = clipSync; }

        public Transfers Tx { get { return tx; } }

        Task Reply(Dictionary<string, object> m) { m["t"] = "opr"; return hub.SendJson(m); }

        public void Start()
        {
            if (showBanner)
            {
                banner = new BannerForm(peer + " dosyalarınıza erişiyor");
                banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
                banner.Show();
            }
            // yukleme: izleyici "start" iletisinde hedef klasoru (dir) bildirir
            tx = new Transfers(Reply, delegate (Dictionary<string, object> m)
            {
                if (clip != null && Json.Str(m, "clip").Length > 0) return clip.Target(m);
                string dir = Json.Str(m, "dir");
                if (dir.Length == 0 || !Directory.Exists(dir)) return null;
                return Path.Combine(dir, Transfers.SafeName(Json.Str(m, "name")));
            });
            if (clip != null) tx.Finished += delegate (string fid, string name, bool inc, string path, string err) { if (inc) clip.Arrived(fid, err); };
        }

        public void Stop()
        {
            if (tx != null) tx.CancelAll();
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
        }

        public void OnMessage(Dictionary<string, object> m)
        {
            if (tx != null && tx.Handle(m)) return;
            string o = Json.Str(m, "o");
            if (o == "ls") List(Json.Str(m, "path"));
            else if (o == "get")
            {
                string p = Json.Str(m, "path"), fid = Json.Str(m, "fid");
                try { tx.SendFile(p, fid, null); }
                catch (Exception ex) { Reply(Json.Make("o", "err", "msg", "Dosya açılamadı: " + ex.Message)); }
            }
            else if (o == "mkdir")
            {
                try { Directory.CreateDirectory(Json.Str(m, "path")); List(Path.GetDirectoryName(Json.Str(m, "path"))); }
                catch (Exception ex) { Reply(Json.Make("o", "err", "msg", "Klasör oluşturulamadı: " + ex.Message)); }
            }
        }

        void List(string path)
        {
            List<object> items = new List<object>();
            try
            {
                if (string.IsNullOrEmpty(path))
                {
                    foreach (DriveInfo d in DriveInfo.GetDrives())
                    {
                        string label = d.Name;
                        try { if (d.IsReady && d.VolumeLabel.Length > 0) label = d.Name + " (" + d.VolumeLabel + ")"; } catch { }
                        items.Add(Json.Make("n", label, "p", d.Name, "d", true, "s", 0, "m", ""));
                    }
                    string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                    items.Insert(0, Json.Make("n", "Kullanıcı klasörü", "p", home, "d", true, "s", 0, "m", ""));
                    items.Insert(1, Json.Make("n", "Masaüstü", "p", Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "d", true, "s", 0, "m", ""));
                }
                else
                {
                    DirectoryInfo di = new DirectoryInfo(path);
                    foreach (DirectoryInfo d in di.GetDirectories())
                    {
                        if ((d.Attributes & (FileAttributes.Hidden | FileAttributes.System)) == (FileAttributes.Hidden | FileAttributes.System)) continue;
                        items.Add(Json.Make("n", d.Name, "p", d.FullName, "d", true, "s", 0, "m", d.LastWriteTime.ToString("yyyy-MM-dd HH:mm")));
                    }
                    foreach (FileInfo f in di.GetFiles())
                        items.Add(Json.Make("n", f.Name, "p", f.FullName, "d", false, "s", f.Length, "m", f.LastWriteTime.ToString("yyyy-MM-dd HH:mm")));
                }
                Reply(Json.Make("o", "ls", "path", path ?? "", "items", items));
            }
            catch (Exception ex) { Reply(Json.Make("o", "err", "msg", "Açılamadı: " + ex.Message)); }
        }
    }

    // Komut satiri: her komut kendi PowerShell isleminde (-EncodedCommand) calisir; bulunulan klasor komutlar arasinda tasinir.
    // Surekli acik tek islem + stdin yontemi Windows'ta komutlari bekletebildigi icin kullanilmaz.
    internal class ShellHost : IHostSession
    {
        const string CwdMark = "@@AGFO-CWD@@";
        readonly Hub hub;
        readonly string peer;
        readonly System.Threading.SynchronizationContext ui;
        BannerForm banner;
        Process proc;
        string cwd;
        bool stopped;

        readonly bool showBanner = true;
        public ShellHost(Hub h, string peerName) { hub = h; peer = peerName; ui = System.Threading.SynchronizationContext.Current; }
        public ShellHost(Hub h, string peerName, bool banner) : this(h, peerName) { showBanner = banner; }

        void Out(string kind, string s)
        {
            Dictionary<string, object> m = Json.Make("t", "opr", "o", kind, "s", s);
            if (ui != null) ui.Post(delegate { if (!stopped) hub.SendJson(m); }, null); else hub.SendJson(m);
        }

        public void Start()
        {
            if (showBanner)
            {
                banner = new BannerForm(peer + " komut satırınızı kullanıyor");
                banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
                banner.Show();
            }
            cwd = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            Out("cwd", cwd);
        }

        void Exec(string cmd)
        {
            if (proc != null) { Out("err", "Önceki komut sürüyor; bitmesini bekleyin ya da Durdur'a basın"); return; }
            string script = "$ProgressPreference='SilentlyContinue'; Set-Location -LiteralPath '" + cwd.Replace("'", "''") + "'; " +
                "try { & {\n" + cmd + "\n} 2>&1 | Out-String -Stream -Width 220 } catch { $_ | Out-String -Stream -Width 220 }; " +
                "Write-Output ('" + CwdMark + "' + (Get-Location).Path)";
            string enc = Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("powershell.exe", "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " + enc);
                psi.UseShellExecute = false; psi.CreateNoWindow = true;
                psi.RedirectStandardInput = true; psi.RedirectStandardOutput = true; psi.RedirectStandardError = true;
                Encoding oem = Encoding.Default;
                try { oem = Encoding.GetEncoding(System.Globalization.CultureInfo.CurrentCulture.TextInfo.OEMCodePage); } catch { }
                psi.StandardOutputEncoding = oem; psi.StandardErrorEncoding = oem;
                psi.WorkingDirectory = Directory.Exists(cwd) ? cwd : Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                Process p = new Process(); p.StartInfo = psi; p.EnableRaisingEvents = true;
                p.OutputDataReceived += delegate (object s, DataReceivedEventArgs e)
                {
                    if (e.Data == null) return;
                    if (e.Data.StartsWith(CwdMark)) { string c = e.Data.Substring(CwdMark.Length).Trim(); if (c.Length > 0) { cwd = c; Out("cwd", c); } }
                    else Out("out", e.Data);
                };
                p.ErrorDataReceived += delegate (object s, DataReceivedEventArgs e) { if (e.Data != null && e.Data.Trim().Length > 0) Out("err", e.Data); };
                p.Exited += delegate
                {
                    if (ui != null) ui.Post(delegate { if (proc == p) proc = null; Out("done", ""); }, null);
                    else { proc = null; Out("done", ""); }
                };
                proc = p;
                p.Start();
                try { p.StandardInput.Close(); } catch { }
                p.BeginOutputReadLine(); p.BeginErrorReadLine();
            }
            catch (Exception ex) { proc = null; Out("err", "PowerShell başlatılamadı: " + ex.Message); Out("done", ""); }
        }

        void Kill()
        {
            Process p = proc; proc = null;
            if (p == null) return;
            try { if (!p.HasExited) p.Kill(); } catch { }
            Out("err", "Komut durduruldu"); Out("done", "");
        }

        public void OnMessage(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o");
            if (o == "in") Exec(Json.Str(m, "s"));
            else if (o == "kill") Kill();
        }

        public void Stop()
        {
            stopped = true;
            Process p = proc; proc = null;
            if (p != null) { try { if (!p.HasExited) p.Kill(); } catch { } }
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
        }
    }
}
