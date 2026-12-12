// AGFO Remote istemcisi - yonetici modu.
// Guvenilir bilgisayari olan makinede program yonetici yetkisiyle calisir; boylece uzaktan
// yonetici pencereleri (yonetici PowerShell vb.) kullanilabilir. Yetki, bilgisayarda bir kez
// verilen Windows onayiyla kurulan "en yuksek yetkiyle calis" zamanlanmis goreviyle saglanir;
// sonraki acilislarda onay penceresi cikmaz.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Security.Principal;
using System.Threading;

namespace AgfoRemote
{
    internal static class Elevation
    {
        public const string TaskName = "AGFO Remote Yonetici";
        public const string ReadyEvent = "AGFORemoteYoneticiHazir";
        static string Marker { get { return Path.Combine(Config.Dir, "yonetici.txt"); } }
        static string Declined { get { return Path.Combine(Config.Dir, "yonetici-red.txt"); } }

        public static bool IsAdmin
        {
            get
            {
                try { using (WindowsIdentity id = WindowsIdentity.GetCurrent()) return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator); }
                catch { return false; }
            }
        }

        public static bool Configured { get { return File.Exists(Marker); } }
        public static bool WasDeclined { get { return File.Exists(Declined); } }

        static int Run(string file, string args)
        {
            try
            {
                ProcessStartInfo p = new ProcessStartInfo(file, args);
                p.UseShellExecute = false; p.CreateNoWindow = true;
                p.RedirectStandardOutput = true; p.RedirectStandardError = true;
                using (Process x = Process.Start(p))
                {
                    string o = x.StandardOutput.ReadToEnd() + x.StandardError.ReadToEnd();
                    if (!x.WaitForExit(20000)) { try { x.Kill(); } catch { } return -1; }
                    if (x.ExitCode != 0) Updater.Log("yonetici: " + file + " " + x.ExitCode + " " + o.Trim());
                    return x.ExitCode;
                }
            }
            catch (Exception ex) { Updater.Log("yonetici: " + ex.Message); return -1; }
        }

        // Yonetici olmayan acilista gorevi baslatir (onay penceresi cikmaz). true: gorev calisti, bu surec kapanmali.
        public static bool StartTask()
        {
            return Run("schtasks.exe", "/Run /TN \"" + TaskName + "\"") == 0;
        }

        // Yonetici olmayan programdan cagrilir: Windows onayi ister ve yonetici kopyasini "/yonetici-kur" ile acar.
        // true: kullanici onay verdi, yeni kopya basladi (bu surec kapanmali). Arka plan is parcacigindan cagirin.
        public static bool RequestSetup(bool hidden)
        {
            try
            {
                string user = Environment.UserDomainName + "\\" + Environment.UserName;
                using (EventWaitHandle ready = new EventWaitHandle(false, EventResetMode.ManualReset, ReadyEvent))
                {
                    ProcessStartInfo p = new ProcessStartInfo(System.Windows.Forms.Application.ExecutablePath,
                        "/yonetici-kur /kullanici \"" + user + "\"" + (hidden ? " /gizli" : ""));
                    p.UseShellExecute = true; p.Verb = "runas";
                    Process.Start(p);
                    try { if (File.Exists(Declined)) File.Delete(Declined); } catch { }
                    // yonetici kopyasi ayni hesapla acildiysa haber verir; vermezse bu kopya calismaya devam eder
                    if (!ready.WaitOne(30000)) { Updater.Log("yonetici modu: yonetici kopyasi baslamadi"); return false; }
                }
                Updater.Log("yonetici modu: onay verildi");
                return true;
            }
            catch (Win32Exception ex)
            {
                if (ex.NativeErrorCode == 1223) { try { File.WriteAllText(Declined, DateTime.Now.ToString("s")); } catch { } Updater.Log("yonetici modu: onay verilmedi"); }
                else Updater.Log("yonetici modu: " + ex.Message);
                return false;
            }
            catch (Exception ex) { Updater.Log("yonetici modu: " + ex.Message); return false; }
        }

        // "/yonetici-kur" ile acilan yonetici kopyasinda: oturum acilisinda en yuksek yetkiyle calisan gorevi kurar.
        public static void InstallTask()
        {
            string exe = System.Windows.Forms.Application.ExecutablePath;
            string user = Environment.UserDomainName + "\\" + Environment.UserName;
            int rc = Run("schtasks.exe", "/Create /F /TN \"" + TaskName + "\" /TR \"\\\"" + exe + "\\\" /gizli\" /SC ONLOGON /RU \"" + user + "\" /IT /RL HIGHEST");
            if (rc == 0)
            {
                try { File.WriteAllText(Marker, DateTime.Now.ToString("s") + "\r\n" + user); } catch { }
                // eski otomatik baslatma kaydi yonetici olmayan kopyayi acardi: gorev onun yerini alir
                try
                {
                    using (Microsoft.Win32.RegistryKey k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                        if (k != null) k.DeleteValue("AGFORemote", false);
                }
                catch { }
                Updater.Log("yonetici modu kuruldu");
            }
        }

        // Otomatik baslatma: gorev kuruluysa gorevi acar/kapatir (yonetici gerekir).
        public static bool TaskEnabled()
        {
            try
            {
                ProcessStartInfo p = new ProcessStartInfo("schtasks.exe", "/Query /TN \"" + TaskName + "\" /FO CSV /NH");
                p.UseShellExecute = false; p.CreateNoWindow = true; p.RedirectStandardOutput = true;
                using (Process x = Process.Start(p))
                {
                    string o = x.StandardOutput.ReadToEnd(); x.WaitForExit(10000);
                    return x.ExitCode == 0 && o.IndexOf("Disabled", StringComparison.OrdinalIgnoreCase) < 0 && o.IndexOf("Devre", StringComparison.OrdinalIgnoreCase) < 0;
                }
            }
            catch { return false; }
        }
        public static void SetTaskEnabled(bool on)
        {
            Run("schtasks.exe", "/Change /TN \"" + TaskName + "\" " + (on ? "/ENABLE" : "/DISABLE"));
        }

        // Guvenilir bilgisayari olan makinede yonetici modu yoksa bir kez onay ister.
        // exit: onay verildiyse cagrilir (program kapanmali, yonetici kopyasi devralir).
        public static void EnsureForTrust(bool hidden, bool userAction, Action exit)
        {
            if (IsAdmin || Configured || !Trust.Any()) return;
            if (!userAction && WasDeclined) return;
            Thread t = new Thread(delegate ()
            {
                if (RequestSetup(hidden)) exit();
            });
            t.IsBackground = true; t.Start();
        }

        // Yonetici PowerShell penceresini bu bilgisayarin masaustunde acar (program yoneticiyse onay cikmaz).
        public static bool OpenAdminPowerShell()
        {
            if (!IsAdmin) return false;
            try
            {
                ProcessStartInfo p = new ProcessStartInfo("powershell.exe", "-NoExit -NoLogo");
                p.UseShellExecute = true;
                p.WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                Process.Start(p);
                return true;
            }
            catch (Exception ex) { Updater.Log("yonetici powershell: " + ex.Message); return false; }
        }
    }
}
