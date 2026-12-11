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
            try { ps = new PsSession(cwd, delegate (string k, string t) { if (k == "cwd") cwd = t; Out(k, t); }); }
            catch (Exception ex) { ps = null; Updater.Log("powershell oturumu acilamadi, tek komut kipine gecildi: " + ex.Message); }
            Out("cwd", cwd);
        }

        PsSession ps;

        void Exec(string cmd)
        {
            if (ps != null) { if (!ps.Run(cmd)) Out("err", "Önceki komut sürüyor; bitmesini bekleyin ya da Durdur'a basın"); return; }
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
            if (ps != null) { if (ps.Stop()) Out("err", "Komut durduruldu"); return; }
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
            if (ps != null) { ps.Dispose(); ps = null; }
            Process p = proc; proc = null;
            if (p != null) { try { if (!p.HasExited) p.Kill(); } catch { } }
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
        }
    }

    // Kalici PowerShell oturumu (Windows PowerShell 5.1, bu islemin icinde). Degiskenler, fonksiyonlar ve klasor
    // komutlar arasinda korunur; cok satirli betikler calisir. Kutuphane derleme gerektirmesin diye yansima ile kullanilir.
    internal class PsSession : IDisposable
    {
        static readonly Type PsType, RfType;
        static readonly System.Reflection.MethodInfo InvokeM;
        static PsSession()
        {
            System.Reflection.Assembly a = System.Reflection.Assembly.Load("System.Management.Automation, Version=3.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35");
            PsType = a.GetType("System.Management.Automation.PowerShell", true);
            RfType = a.GetType("System.Management.Automation.Runspaces.RunspaceFactory", true);
            // Invoke() ile Invoke<T>() ayni ada sahip: genel olmayan, parametresiz olani sec
            foreach (System.Reflection.MethodInfo m in PsType.GetMethods())
                if (m.Name == "Invoke" && !m.IsGenericMethodDefinition && m.GetParameters().Length == 0) { InvokeM = m; break; }
            if (InvokeM == null) throw new Exception("PowerShell.Invoke bulunamadı");
        }

        readonly object runspace;
        readonly Action<string, string> output;  // tur (out, err, cwd, done), metin
        readonly object lk = new object();
        object current;
        bool busy, disposed;

        public PsSession(string startDir, Action<string, string> outp)
        {
            output = outp;
            runspace = RfType.GetMethod("CreateRunspace", Type.EmptyTypes).Invoke(null, null);
            runspace.GetType().GetMethod("Open", Type.EmptyTypes).Invoke(runspace, null);
            object proxy = runspace.GetType().GetProperty("SessionStateProxy").GetValue(runspace, null);
            proxy.GetType().GetMethod("SetVariable", new[] { typeof(string), typeof(object) }).Invoke(proxy, new object[] { "__agfo", new AgfoShellSink(this) });
            Invoke("$ProgressPreference='SilentlyContinue'; try { [Console]::OutputEncoding = [Text.Encoding]::GetEncoding([Globalization.CultureInfo]::CurrentCulture.TextInfo.OEMCodePage) } catch {}; try { Set-ExecutionPolicy -Scope Process Bypass -Force -ErrorAction SilentlyContinue } catch {}; Set-Location -LiteralPath '" + startDir.Replace("'", "''") + "'; " +
                // klavyeden cevap bekleyen komutlar burada bekleyemez: soruyu yazip bos cevapla devam et
                "function global:Read-Host { param([Parameter(Position=0)]$Prompt, [switch]$AsSecureString, [switch]$MaskInput) if ($Prompt) { $__agfo.Line([string]$Prompt + ' (uzaktan: bos cevap)') }; if ($AsSecureString) { New-Object Security.SecureString } else { '' } }; " +
                "function global:Pause { }");
        }

        internal void Emit(string kind, string text) { if (!disposed) output(kind, text); }

        object NewPs(string script)
        {
            object p = PsType.GetMethod("Create", Type.EmptyTypes).Invoke(null, null);
            PsType.GetProperty("Runspace").SetValue(p, runspace, null);
            PsType.GetMethod("AddScript", new[] { typeof(string) }).Invoke(p, new object[] { script });
            return p;
        }

        void Invoke(string script)
        {
            object p = NewPs(script);
            try { InvokeM.Invoke(p, null); }
            finally { ((IDisposable)p).Dispose(); }
        }

        // false: onceki komut suruyor
        public bool Run(string cmd)
        {
            lock (lk) { if (busy || disposed) return false; busy = true; }
            string script =
                "try { . {\n" + cmd + "\n} *>&1 | Out-String -Stream -Width 220 | ForEach-Object { $__agfo.Line($_) } } " +
                "catch { $_ | Out-String -Stream -Width 220 | ForEach-Object { $__agfo.Err($_) } }; " +
                "$__agfo.Cwd((Get-Location).Path)";
            System.Threading.Thread t = new System.Threading.Thread(delegate ()
            {
                object p = null;
                try
                {
                    p = NewPs(script);
                    lock (lk) current = p;
                    InvokeM.Invoke(p, null);
                }
                catch (System.Reflection.TargetInvocationException ex)
                {
                    Exception e = ex.InnerException ?? ex;
                    if (!(e.GetType().Name.Contains("PipelineStopped"))) Emit("err", e.Message);
                }
                catch (Exception ex) { Emit("err", ex.Message); }
                finally
                {
                    lock (lk) { current = null; busy = false; }
                    try { if (p != null) ((IDisposable)p).Dispose(); } catch { }
                    Emit("done", "");
                }
            });
            t.IsBackground = true;
            t.Start();
            return true;
        }

        public bool Stop()
        {
            object p;
            lock (lk) p = current;
            if (p == null) return false;
            try { PsType.GetMethod("Stop", Type.EmptyTypes).Invoke(p, null); } catch { }
            return true;
        }

        public void Dispose()
        {
            disposed = true;
            Stop();
            try { ((IDisposable)runspace).Dispose(); } catch { }
        }
    }

    // PowerShell betiginin ciktiyi gonderdigi nesne ($__agfo)
    public class AgfoShellSink
    {
        readonly PsSession s;
        internal AgfoShellSink(object owner) { s = (PsSession)owner; }
        public void Line(string t) { s.Emit("out", t ?? ""); }
        public void Err(string t) { if (t != null && t.Trim().Length > 0) s.Emit("err", t); }
        public void Cwd(string t) { if (!string.IsNullOrEmpty(t)) s.Emit("cwd", t); }
    }
}
