// AGFO Remote istemcisi - otomatik guncelleme
// Hub "welcome" iletisinde sunucudaki surumu (cv) bildirir. Daha yeniyse kaynak kod
// https://<sunucu>/k/<token>/guncelle.json adresinden alinir, bu bilgisayarda csc.exe ile
// derlenir, program kapanir ve kucuk bir betik yeni exe'yi yerine koyup yeniden baslatir.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace AgfoRemote
{
    internal static class Updater
    {
        static int busy;
        static string failed = "";

        public static bool IsNewer(string remote, string local)
        {
            if (string.IsNullOrEmpty(remote)) return false;
            string[] a = remote.Split('.'), b = local.Split('.');
            for (int i = 0; i < Math.Max(a.Length, b.Length); i++)
            {
                int x = 0, y = 0;
                if (i < a.Length) int.TryParse(a[i], out x);
                if (i < b.Length) int.TryParse(b[i], out y);
                if (x != y) return x > y;
            }
            return false;
        }

        // Yerel kayit: %LOCALAPPDATA%\AGFO Remote\agfo-remote.log (en fazla ~200 KB)
        public static void Log(string msg)
        {
            try
            {
                string p = Path.Combine(Config.Dir, "agfo-remote.log");
                if (File.Exists(p) && new FileInfo(p).Length > 200 * 1024) File.Delete(p);
                File.AppendAllText(p, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + msg + "\r\n", Encoding.UTF8);
            }
            catch { }
        }

        public static bool ShouldRun(string remote)
        {
            return IsNewer(remote, Program.Version) && remote != failed && busy == 0;
        }

        // ready: derleme bitti, betik hazir -> cagiran programi kapatir. fail: hata metni.
        public static void Start(Config cfg, string remote, bool hidden, Action<string> progress, Action ready, Action<string> fail)
        {
            if (Interlocked.CompareExchange(ref busy, 1, 0) != 0) return;
            Thread t = new Thread(delegate ()
            {
                try
                {
                    Log("guncelleme basliyor " + Program.Version + " -> " + remote);
                    progress("Güncelleme indiriliyor (" + remote + ")…");
                    string url = SourceUrl(cfg);
                    string body;
                    using (WebClient wc = new WebClient())
                    {
                        wc.Encoding = Encoding.UTF8;
                        wc.Headers[HttpRequestHeader.CacheControl] = "no-cache";
                        body = wc.DownloadString(url);
                    }
                    JavaScriptSerializer js = new JavaScriptSerializer();
                    js.MaxJsonLength = 16 * 1024 * 1024;
                    Dictionary<string, object> m = js.Deserialize<Dictionary<string, object>>(body);
                    Dictionary<string, object> files = Json.Obj(m, "files");
                    string ver = Json.Str(m, "version");
                    if (files == null || files.Count == 0 || !IsNewer(ver, Program.Version)) throw new Exception("sunucuda yeni sürüm yok");

                    string dir = Path.Combine(Config.Dir, "guncelleme");
                    string src = Path.Combine(dir, "src");
                    if (Directory.Exists(dir)) Directory.Delete(dir, true);
                    Directory.CreateDirectory(src);
                    foreach (KeyValuePair<string, object> f in files)
                    {
                        string name = Path.GetFileName(f.Key);
                        if (!name.EndsWith(".cs", StringComparison.OrdinalIgnoreCase)) continue;
                        File.WriteAllText(Path.Combine(src, name), Convert.ToString(f.Value), new UTF8Encoding(true));
                    }

                    progress("Güncelleme derleniyor…");
                    string csc = FindCsc();
                    if (csc == null) throw new Exception("derleyici bulunamadı");
                    string outExe = Path.Combine(dir, "AGFORemote.exe");
                    ProcessStartInfo psi = new ProcessStartInfo(csc, CompileArgs(csc, outExe, Path.Combine(src, "*.cs")));
                    psi.UseShellExecute = false; psi.CreateNoWindow = true;
                    psi.RedirectStandardOutput = true; psi.RedirectStandardError = true;
                    string log;
                    using (Process p = Process.Start(psi))
                    {
                        log = p.StandardOutput.ReadToEnd() + p.StandardError.ReadToEnd();
                        if (!p.WaitForExit(180000)) { try { p.Kill(); } catch { } throw new Exception("derleme zaman aşımı"); }
                        if (p.ExitCode != 0 || !File.Exists(outExe))
                        {
                            File.WriteAllText(Path.Combine(dir, "derleme.log"), log, Encoding.UTF8);
                            throw new Exception("derleme başarısız");
                        }
                    }

                    string exe = Path.Combine(Config.Dir, "AGFORemote.exe");
                    string cmd = Path.Combine(dir, "degistir.cmd");
                    int pid = Process.GetCurrentProcess().Id;
                    StringBuilder sb = new StringBuilder();
                    sb.Append("@echo off\r\n");
                    sb.Append(":bekle\r\n");
                    sb.Append("tasklist /fi \"PID eq " + pid + "\" 2>nul | find /i \"AGFORemote\" >nul && (ping -n 2 127.0.0.1 >nul & goto bekle)\r\n");
                    sb.Append("set n=0\r\n");
                    sb.Append(":kopyala\r\n");
                    // yollar betige yazilmaz (ASCII betikte "ş" gibi harfler bozulur): betigin kendi klasorunden (%~dp0) turetilir
                    string rel = Path.GetFileName(outExe);
                    string up = string.Equals(Path.GetFullPath(Path.Combine(dir, "..")).TrimEnd('\\'), Config.Dir.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase) ? "%~dp0..\\" : null;
                    if (up == null) throw new Exception("guncelleme klasoru beklenen yerde degil");
                    sb.Append("copy /y \"%~dp0" + rel + "\" \"" + up + "AGFORemote.exe\" >nul 2>&1 || (set /a n+=1 & ping -n 2 127.0.0.1 >nul & if !n! lss 15 goto kopyala)\r\n");
                    sb.Append("del /q \"" + up + "klasik.txt\" >nul 2>&1\r\n");
                    sb.Append("start \"\" \"" + up + "AGFORemote.exe\"" + (hidden ? " /gizli" : "") + "\r\n");
                    File.WriteAllText(cmd, sb.ToString(), Encoding.ASCII);

                    ProcessStartInfo run = new ProcessStartInfo("cmd.exe", "/v:on /c \"\"" + cmd + "\"\"");
                    run.UseShellExecute = false; run.CreateNoWindow = true;
                    run.WorkingDirectory = Config.Dir;
                    Process.Start(run);
                    Log("guncelleme derlendi, yeniden baslatiliyor");
                    ready();
                }
                catch (Exception ex)
                {
                    failed = remote;
                    Log("guncelleme hatasi: " + ex.Message);
                    Interlocked.Exchange(ref busy, 0);
                    fail("Güncelleme yapılamadı: " + ex.Message);
                }
            });
            t.IsBackground = true;
            t.Start();
        }

        // Derleme komutu: WinForms + yeni arayuz (WPF) kutuphaneleri. kur.bat ile ayni liste.
        public static string CompileArgs(string csc, string outExe, string sources)
        {
            string wpf = Path.Combine(Path.GetDirectoryName(csc), "WPF");
            string icon = "";
            try
            {
                string ico = Path.Combine(Path.GetDirectoryName(outExe), "agfo.ico");
                AppIcon.WriteIco(ico);
                icon = " /win32icon:\"" + ico + "\"";
            }
            catch { }
            return "/nologo /target:winexe /optimize+ /out:\"" + outExe + "\" /lib:\"" + wpf + "\"" + icon +
                " /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll" +
                " /r:System.Xaml.dll /r:WindowsBase.dll /r:PresentationCore.dll /r:PresentationFramework.dll /r:WindowsFormsIntegration.dll" +
                " \"" + sources + "\"";
        }

        static string SourceUrl(Config cfg)
        {
            Uri u = new Uri(cfg.Server);
            string scheme = u.Scheme == "ws" ? "http" : "https";
            return scheme + "://" + u.Authority + "/k/" + Uri.EscapeDataString(cfg.Key) + "/guncelle.json?r=2";
        }

        static string FindCsc()
        {
            string win = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            string[] c = {
                Path.Combine(win, @"Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
                Path.Combine(win, @"Microsoft.NET\Framework\v4.0.30319\csc.exe")
            };
            foreach (string p in c) if (File.Exists(p)) return p;
            return null;
        }
    }
}
