// AGFO Remote istemcisi - giris noktasi
// Yeni arayuz (WPF) acilir; acilamazsa klasik pencereye (WinForms) gecer ve bunu klasik.txt ile hatirlar.
using System;
using System.IO;
using System.Net;
using System.Runtime.CompilerServices;
using System.Threading;

namespace AgfoRemote
{
    internal static class Program
    {
        public const string Version = "2.9.1";

        // ikinci kez acilinca calisan programin penceresi one gelir (arka plan is parcacigindan cagrilir)
        public static event Action ShowRequested;

        static Mutex mainMutex;
        static string ArgAfter(string[] a, string k) { int i = Array.IndexOf(a, k); return i >= 0 && i + 1 < a.Length ? a[i + 1] : null; }

        [STAThread]
        static void Main(string[] args)
        {
            // kilit ekrani destegi: SYSTEM gozetici ve oturumdaki ekran yardimcisi (pencere acmaz)
            if (Array.IndexOf(args, "/sistem") >= 0) { SecureDesktop.RunSupervisor(); return; }
            if (Array.IndexOf(args, "/ekran-yardimcisi") >= 0) { SecureDesktop.RunHelper(args); return; }
            bool test = Array.IndexOf(args, "/deneme") >= 0;
            string mutexName = test ? "AGFORemoteClientDeneme" : "AGFORemoteClient";
            {
                string showName = test ? "AGFORemoteClientDenemeGoster" : "AGFORemoteClientGoster";
                if (!test && Array.IndexOf(args, "/yonetici-kur") >= 0)
                {
                    // yonetici modu kurulumu: Windows onayindan sonra acilan yonetici kopyasi
                    string want = ArgAfter(args, "/kullanici");
                    string me = Environment.UserDomainName + "\\" + Environment.UserName;
                    if (!Elevation.IsAdmin || (want != null && !string.Equals(want, me, StringComparison.OrdinalIgnoreCase)))
                    {
                        Updater.Log("yonetici modu kurulmadi: onay baska bir hesapla verildi (" + me + ")");
                        return;
                    }
                    try { using (EventWaitHandle ev = EventWaitHandle.OpenExisting(Elevation.ReadyEvent)) ev.Set(); } catch { }
                    mainMutex = new Mutex(false, mutexName);
                    bool got;
                    try { got = mainMutex.WaitOne(60000); } catch (AbandonedMutexException) { got = true; }
                    if (!got) return;
                    Elevation.InstallTask();
                }
                else
                {
                    bool created;
                    mainMutex = new Mutex(true, mutexName, out created);
                    if (!created)
                    {
                        // zaten calisiyor: acik olan pencereyi one getir, mesaj gosterme
                        try
                        {
                            Native.AllowSetForegroundWindow(-1);
                            using (EventWaitHandle ev = EventWaitHandle.OpenExisting(showName)) ev.Set();
                        }
                        catch { }
                        return;
                    }
                    if (!test && !Elevation.IsAdmin && Elevation.Configured)
                    {
                        // yonetici modu kurulu: gorevi baslat (onay penceresi cikmaz), bu kopya kapanir
                        mainMutex.ReleaseMutex();
                        if (Elevation.StartTask()) return;
                        try { mainMutex.WaitOne(0); } catch (AbandonedMutexException) { }
                    }
                }
                try
                {
                    EventWaitHandle show = new EventWaitHandle(false, EventResetMode.AutoReset, showName);
                    Thread th = new Thread(delegate ()
                    {
                        while (true)
                        {
                            show.WaitOne();
                            try { Action a = ShowRequested; if (a != null) a(); } catch { }
                        }
                    });
                    th.IsBackground = true; th.Start();
                }
                catch { }
                try { Native.SetProcessDPIAware(); } catch { }
                try { ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; } catch { } // TLS 1.2
                try { ServicePointManager.UseNagleAlgorithm = false; } catch { } // kucuk iletiler (fare, klavye) beklemeden gitsin
                System.Windows.Forms.Application.EnableVisualStyles();
                System.Windows.Forms.Application.SetCompatibleTextRenderingDefault(false);
                Config cfg = Config.Load();
                if (cfg == null)
                {
                    System.Windows.Forms.MessageBox.Show("agfo-remote.json bulunamadı ya da eksik. Paketi kişisel linkinizden yeniden indirin.", "AGFO Remote");
                    return;
                }
                bool hidden = Array.IndexOf(args, "/gizli") >= 0;
                if (!test && Elevation.IsAdmin && Trust.Any())
                {
                    Thread sd = new Thread(SecureDesktop.Ensure); sd.IsBackground = true; sd.Start();
                }
                string classic = Path.Combine(Config.Dir, "klasik.txt");
                if (!File.Exists(classic) && Array.IndexOf(args, "/klasik") < 0)
                {
                    try
                    {
                        if (RunModern(cfg, hidden)) return;
                    }
                    catch (Exception ex)
                    {
                        Updater.Log("yeni arayuz acilamadi: " + ex);
                        try { File.WriteAllText(classic, DateTime.Now.ToString("s") + "\r\n" + ex); } catch { }
                    }
                }
                SynchronizationContext.SetSynchronizationContext(null);
                System.Windows.Forms.Application.Run(new MainForm(cfg, hidden));
            }
        }

        // true: program normal kapandi. false/istisna: klasik pencereye gec.
        [MethodImpl(MethodImplOptions.NoInlining)]
        static bool RunModern(Config cfg, bool hidden)
        {
            System.Windows.Application app = new System.Windows.Application();
            app.ShutdownMode = System.Windows.ShutdownMode.OnExplicitShutdown;
            SynchronizationContext.SetSynchronizationContext(new System.Windows.Threading.DispatcherSynchronizationContext(System.Windows.Threading.Dispatcher.CurrentDispatcher));
            System.Windows.Forms.Integration.WindowsFormsHost.EnableWindowsFormsInterop();
            MainWindow w = null;
            app.DispatcherUnhandledException += delegate (object s, System.Windows.Threading.DispatcherUnhandledExceptionEventArgs e)
            {
                Updater.Log("arayuz hatasi: " + e.Exception);
                e.Handled = true;
                // pencere hic cizilemeden hata: klasik pencereye gec
                if (w != null && !w.Rendered && w.IsVisible && !w.FailedEarly)
                {
                    w.FailedEarly = true;
                    try { File.WriteAllText(Path.Combine(Config.Dir, "klasik.txt"), DateTime.Now.ToString("s") + "\r\n" + e.Exception); } catch { }
                    w.ExitApp();
                }
            };
            w = new MainWindow(cfg, hidden);
            app.Run();
            return !w.FailedEarly;
        }
    }
}
