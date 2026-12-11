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

        public FileHost(Hub h, string peerName) { hub = h; peer = peerName; }

        Task Reply(Dictionary<string, object> m) { m["t"] = "opr"; return hub.SendJson(m); }

        public void Start()
        {
            banner = new BannerForm(peer + " dosyalarınıza erişiyor");
            banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
            banner.Show();
            // yukleme: izleyici "start" iletisinde hedef klasoru (dir) bildirir
            tx = new Transfers(Reply, delegate (Dictionary<string, object> m)
            {
                string dir = Json.Str(m, "dir");
                if (dir.Length == 0 || !Directory.Exists(dir)) return null;
                return Path.Combine(dir, Transfers.SafeName(Json.Str(m, "name")));
            });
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

    internal class ShellHost : IHostSession
    {
        const string CwdMark = "@@AGFO-CWD@@";
        readonly Hub hub;
        readonly string peer;
        BannerForm banner;
        Process proc;
        readonly System.Threading.SynchronizationContext ui;

        public ShellHost(Hub h, string peerName) { hub = h; peer = peerName; ui = System.Threading.SynchronizationContext.Current; }

        void Out(string kind, string s)
        {
            Dictionary<string, object> m = Json.Make("t", "opr", "o", kind, "s", s);
            if (ui != null) ui.Post(delegate { hub.SendJson(m); }, null); else hub.SendJson(m);
        }

        public void Start()
        {
            banner = new BannerForm(peer + " komut satırınızı kullanıyor");
            banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
            banner.Show();
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("powershell.exe", "-NoLogo -NoProfile -ExecutionPolicy Bypass -Command -");
                psi.UseShellExecute = false; psi.CreateNoWindow = true;
                psi.RedirectStandardInput = true; psi.RedirectStandardOutput = true; psi.RedirectStandardError = true;
                psi.StandardOutputEncoding = Encoding.UTF8; psi.StandardErrorEncoding = Encoding.UTF8;
                psi.WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                proc = new Process(); proc.StartInfo = psi; proc.EnableRaisingEvents = true;
                proc.OutputDataReceived += delegate (object s, DataReceivedEventArgs e)
                {
                    if (e.Data == null) return;
                    if (e.Data.StartsWith(CwdMark)) Out("cwd", e.Data.Substring(CwdMark.Length));
                    else Out("out", e.Data);
                };
                proc.ErrorDataReceived += delegate (object s, DataReceivedEventArgs e) { if (e.Data != null) Out("err", e.Data); };
                proc.Exited += delegate { Out("exit", "Komut satırı kapandı"); };
                proc.Start();
                proc.BeginOutputReadLine(); proc.BeginErrorReadLine();
                Exec("[Console]::OutputEncoding=[Text.Encoding]::UTF8");
            }
            catch (Exception ex) { Out("err", "PowerShell başlatılamadı: " + ex.Message); }
        }

        // Komut UTF-8/base64 ile gecer; boylece Turkce karakterler konsol kod sayfasindan etkilenmez
        void Exec(string cmd)
        {
            if (proc == null || proc.HasExited) return;
            string b64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(cmd));
            proc.StandardInput.WriteLine("try { Invoke-Expression ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + b64 + "'))) | Out-String -Stream -Width 200 } catch { Write-Error $_ }; Write-Output ('" + CwdMark + "' + (Get-Location).Path)");
            proc.StandardInput.Flush();
        }

        public void OnMessage(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o");
            if (o == "in") Exec(Json.Str(m, "s"));
            else if (o == "stop") { Stop(); hub.SendJson(Json.Make("t", "end")); }
        }

        public void Stop()
        {
            if (proc != null)
            {
                try { if (!proc.HasExited) proc.Kill(); } catch { }
                try { proc.Dispose(); } catch { }
                proc = null;
            }
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
        }
    }
}
