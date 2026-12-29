// AGFO Remote istemcisi - kilit ekrani ve guvenli masaustu destegi (2.9.0).
// Windows kilit ekrani ve UAC onay penceresi ayri, korunakli bir masaustunde (Winlogon) calisir;
// kullanici hesabindaki program buraya klavye/fare gonderemez, goruntusunu de alamaz.
// Cozum (yalniz yonetici modu kurulu, guvenilir bilgisayarlarda):
//   * "AGFO Remote Sistem" zamanlanmis gorevi bilgisayar acilinca SYSTEM hesabiyla "/sistem" calistirir.
//     Bu gozetici, etkin oturuma SYSTEM yetkili bir "/ekran-yardimcisi" baslatir ve ayakta tutar.
//   * Yardimci, yalniz o oturumdaki kullanicinin baglanabildigi bir adlandirilmis kanal (pipe) acar;
//     program kilit ekrani/UAC acikken goruntuyu ve klavye/fareyi bu kanal uzerinden yardimciya yaptirir.
//   * Sistem kopyasi yalniz yoneticinin yazabildigi Program Files altina, surum klasoruyle kopyalanir.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal static class SecureDesktop
    {
        public const string TaskName = "AGFO Remote Sistem";
        const string PipePrefix = "AGFORemoteEkran-";

        // ---------------- Win32 ----------------
        [DllImport("kernel32.dll")] static extern uint WTSGetActiveConsoleSessionId();
        [DllImport("kernel32.dll")] static extern bool ProcessIdToSessionId(uint pid, out uint sid);
        [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll", SetLastError = true)] static extern bool CloseHandle(IntPtr h);
        [DllImport("advapi32.dll", SetLastError = true)] static extern bool OpenProcessToken(IntPtr p, uint access, out IntPtr tok);
        [DllImport("advapi32.dll", SetLastError = true)]
        static extern bool DuplicateTokenEx(IntPtr tok, uint access, IntPtr attrs, int impLevel, int tokType, out IntPtr newTok);
        [DllImport("advapi32.dll", SetLastError = true)] static extern bool SetTokenInformation(IntPtr tok, int cls, ref uint val, int len);
        [DllImport("wtsapi32.dll", SetLastError = true)] static extern bool WTSQueryUserToken(uint sid, out IntPtr tok);

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct STARTUPINFO
        {
            public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
            public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2; public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_INFORMATION { public IntPtr hProcess, hThread; public int dwProcessId, dwThreadId; }
        [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool CreateProcessAsUser(IntPtr tok, string app, StringBuilder cmd, IntPtr pa, IntPtr ta, bool inherit,
            uint flags, IntPtr env, string dir, ref STARTUPINFO si, out PROCESS_INFORMATION pi);

        [DllImport("user32.dll", SetLastError = true)] static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
        [DllImport("user32.dll", SetLastError = true)] static extern bool SetThreadDesktop(IntPtr h);
        [DllImport("user32.dll", SetLastError = true)] static extern bool CloseDesktop(IntPtr h);
        [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool GetUserObjectInformation(IntPtr h, int index, StringBuilder buf, int len, out int needed);
        [DllImport("sas.dll")] static extern void SendSAS(bool asUser);
        [DllImport("user32.dll")] static extern int GetSystemMetrics(int i);

        const uint MAXIMUM_ALLOWED = 0x02000000, DESKTOP_SWITCHDESKTOP = 0x0100, DESKTOP_READOBJECTS = 0x0001;

        // ---------------- ortak ----------------
        static string DataDir
        {
            get
            {
                string d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "AGFO Remote");
                try { Directory.CreateDirectory(d); } catch { }
                return d;
            }
        }
        static string SysDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "AGFO Remote Sistem"); } }

        static void SysLog(string msg)
        {
            try
            {
                string p = Path.Combine(DataDir, "sistem.log");
                if (File.Exists(p) && new FileInfo(p).Length > 200 * 1024) File.Delete(p);
                File.AppendAllText(p, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  [" + Process.GetCurrentProcess().Id + "] " + msg + "\r\n", Encoding.UTF8);
            }
            catch { }
        }

        static string DesktopName(IntPtr h)
        {
            StringBuilder sb = new StringBuilder(256); int n;
            return GetUserObjectInformation(h, 2, sb, sb.Capacity * 2, out n) ? sb.ToString() : "";
        }

        // ---------------- kurulum (yonetici modundaki programdan) ----------------
        // Sistem gorevini bu surum icin kurar/gunceller ve baslatir. Arka plan is parcacigindan cagirin.
        public static void Ensure()
        {
            if (!Elevation.IsAdmin) return;
            try
            {
                string verDir = Path.Combine(SysDir, Program.Version);
                string exe = Path.Combine(verDir, "AGFORemoteSistem.exe");
                string marker = Path.Combine(DataDir, "sistem-surum.txt");
                bool current = File.Exists(exe) && File.Exists(marker) && File.ReadAllText(marker).Trim() == Program.Version && TaskExists();
                if (!current)
                {
                    Directory.CreateDirectory(verDir);
                    File.Copy(Application.ExecutablePath, exe, true);
                    RunTool("schtasks.exe", "/End /TN \"" + TaskName + "\"");
                    string xml = Path.Combine(Path.GetTempPath(), "agfo-remote-sistem.xml");
                    File.WriteAllText(xml, TaskXml(exe), Encoding.Unicode);
                    int rc = RunTool("schtasks.exe", "/Create /F /TN \"" + TaskName + "\" /XML \"" + xml + "\"");
                    try { File.Delete(xml); } catch { }
                    if (rc != 0) { Updater.Log("kilit ekrani destegi kurulamadi (gorev " + rc + ")"); return; }
                    File.WriteAllText(marker, Program.Version);
                    // Ctrl+Alt+Del dugmesi: yazilimla SAS uretimine izin (ayarli degilse)
                    try
                    {
                        using (Microsoft.Win32.RegistryKey k = Microsoft.Win32.Registry.LocalMachine.CreateSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"))
                            if (k.GetValue("SoftwareSASGeneration") == null) k.SetValue("SoftwareSASGeneration", 1, Microsoft.Win32.RegistryValueKind.DWord);
                    }
                    catch { }
                    Updater.Log("kilit ekrani destegi kuruldu " + Program.Version);
                    // eski surum klasorlerini temizle
                    foreach (string d in Directory.GetDirectories(SysDir))
                        if (!string.Equals(Path.GetFileName(d), Program.Version, StringComparison.OrdinalIgnoreCase))
                            try { Directory.Delete(d, true); } catch { }
                }
                RunTool("schtasks.exe", "/Run /TN \"" + TaskName + "\"");
            }
            catch (Exception ex) { Updater.Log("kilit ekrani destegi: " + ex.Message); }
        }

        static bool TaskExists() { return RunTool("schtasks.exe", "/Query /TN \"" + TaskName + "\"") == 0; }

        static int RunTool(string file, string args)
        {
            try
            {
                ProcessStartInfo p = new ProcessStartInfo(file, args);
                p.UseShellExecute = false; p.CreateNoWindow = true; p.RedirectStandardOutput = true; p.RedirectStandardError = true;
                using (Process x = Process.Start(p))
                {
                    x.StandardOutput.ReadToEnd(); x.StandardError.ReadToEnd();
                    if (!x.WaitForExit(20000)) { try { x.Kill(); } catch { } return -1; }
                    return x.ExitCode;
                }
            }
            catch { return -1; }
        }

        static string TaskXml(string exe)
        {
            return "<?xml version=\"1.0\" encoding=\"UTF-16\"?>\r\n" +
                "<Task version=\"1.2\" xmlns=\"http://schemas.microsoft.com/windows/2004/02/mit/task\">" +
                "<RegistrationInfo><Description>AGFO Remote: kilit ekrani ve yonetici onay ekrani destegi</Description></RegistrationInfo>" +
                "<Triggers><BootTrigger><Enabled>true</Enabled></BootTrigger></Triggers>" +
                "<Principals><Principal id=\"Author\"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>" +
                "<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" +
                "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>" +
                "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit><StartWhenAvailable>true</StartWhenAvailable>" +
                "<RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>" +
                "<IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>" +
                "<Enabled>true</Enabled><Hidden>true</Hidden></Settings>" +
                "<Actions Context=\"Author\"><Exec><Command>" + System.Security.SecurityElement.Escape(exe) + "</Command><Arguments>/sistem</Arguments></Exec></Actions>" +
                "</Task>";
        }

        // ---------------- gozetici: "/sistem" (SYSTEM, oturum 0) ----------------
        public static void RunSupervisor()
        {
            bool created;
            using (Mutex one = new Mutex(true, "Global\\AGFORemoteSistem", out created))
            {
                if (!created) return;
                SysLog("gozetici basladi " + Program.Version);
                uint curSession = 0xFFFFFFFF; Process helper = null;
                while (true)
                {
                    try
                    {
                        uint s = WTSGetActiveConsoleSessionId();
                        bool alive = helper != null && !helper.HasExited;
                        if (s != 0xFFFFFFFF && s != 0 && (!alive || s != curSession))
                        {
                            if (alive) { try { helper.Kill(); } catch { } }
                            helper = LaunchHelper(s);
                            curSession = s;
                            if (helper == null) Thread.Sleep(5000);
                        }
                    }
                    catch (Exception ex) { SysLog("gozetici: " + ex.Message); }
                    Thread.Sleep(2000);
                }
            }
        }

        static Process LaunchHelper(uint session)
        {
            IntPtr tok = IntPtr.Zero, dup = IntPtr.Zero;
            try
            {
                if (!OpenProcessToken(GetCurrentProcess(), 0x000F01FF, out tok)) { SysLog("token acilamadi " + Marshal.GetLastWin32Error()); return null; }
                if (!DuplicateTokenEx(tok, 0x02000000, IntPtr.Zero, 2, 1, out dup)) { SysLog("token kopyalanamadi " + Marshal.GetLastWin32Error()); return null; }
                if (!SetTokenInformation(dup, 12, ref session, 4)) { SysLog("oturum atanamadi " + Marshal.GetLastWin32Error()); return null; }
                STARTUPINFO si = new STARTUPINFO(); si.cb = Marshal.SizeOf(typeof(STARTUPINFO)); si.lpDesktop = "winsta0\\default";
                PROCESS_INFORMATION pi;
                string exe = Application.ExecutablePath;
                StringBuilder cmd = new StringBuilder("\"" + exe + "\" /ekran-yardimcisi /ana " + Process.GetCurrentProcess().Id);
                if (!CreateProcessAsUser(dup, exe, cmd, IntPtr.Zero, IntPtr.Zero, false, 0x08000000 /*CREATE_NO_WINDOW*/, IntPtr.Zero,
                    Path.GetDirectoryName(exe), ref si, out pi))
                { SysLog("yardimci baslatilamadi " + Marshal.GetLastWin32Error()); return null; }
                CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
                SysLog("yardimci baslatildi, oturum " + session + ", pid " + pi.dwProcessId);
                return Process.GetProcessById(pi.dwProcessId);
            }
            catch (Exception ex) { SysLog("yardimci: " + ex.Message); return null; }
            finally { if (dup != IntPtr.Zero) CloseHandle(dup); if (tok != IntPtr.Zero) CloseHandle(tok); }
        }

        // ---------------- yardimci: "/ekran-yardimcisi" (SYSTEM, kullanici oturumu) ----------------
        public static void RunHelper(string[] args)
        {
            try { Native.SetProcessDPIAware(); } catch { }
            int parent = 0; int i = Array.IndexOf(args, "/ana"); if (i >= 0 && i + 1 < args.Length) int.TryParse(args[i + 1], out parent);
            uint session; ProcessIdToSessionId((uint)Process.GetCurrentProcess().Id, out session);
            bool created;
            using (Mutex one = new Mutex(true, "Global\\AGFORemoteEkran-" + session, out created))
            {
                if (!created) return;
                if (parent > 0)
                {
                    Thread w = new Thread(delegate ()
                    {
                        try { Process.GetProcessById(parent).WaitForExit(); } catch { }
                        Environment.Exit(0);
                    });
                    w.IsBackground = true; w.Start();
                }
                // kanal, penceresi olmayan ayri bir is parcaciginda (masaustu degistirebilmek icin)
                Thread srv = new Thread(delegate ()
                {
                    while (true)
                    {
                        SecurityIdentifier user = SessionUser(session);
                        if (user == null) { Thread.Sleep(5000); continue; }
                        try { Serve(session, user); }
                        catch (Exception ex) { SysLog("yardimci kanal: " + ex.Message); Thread.Sleep(1000); }
                    }
                });
                srv.SetApartmentState(ApartmentState.MTA);
                srv.Start();
                srv.Join();
            }
        }

        static SecurityIdentifier SessionUser(uint session)
        {
            IntPtr tok;
            if (!WTSQueryUserToken(session, out tok)) return null;
            try { using (WindowsIdentity id = new WindowsIdentity(tok)) return id.User; }
            catch { return null; }
            finally { CloseHandle(tok); }
        }

        // Kanal iletileri: istek [1 bayt tur] + govde; yanit uzunluk onekli.
        //   'G' w,h (i32)  -> [i32 sw][i32 sh][i32 w][i32 h][w*h*3 BGR] (basarisizsa sw=0)
        //   'I' tur(i32: 0 mm,1 md,2 mu,3 wh,4 kd,5 ku) x y b d vk -> [i32 0]
        //   'S'            -> [i32 0/1] Ctrl+Alt+Del
        //   'D'            -> [i32 1 ise giris masaustu Default degil]
        static void Serve(uint session, SecurityIdentifier user)
        {
            PipeSecurity ps = new PipeSecurity();
            ps.AddAccessRule(new PipeAccessRule(user, PipeAccessRights.ReadWrite, AccessControlType.Allow));
            ps.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null), PipeAccessRights.FullControl, AccessControlType.Allow));
            using (NamedPipeServerStream pipe = new NamedPipeServerStream(PipePrefix + session, PipeDirection.InOut, 1,
                PipeTransmissionMode.Byte, PipeOptions.None, 1 << 16, 1 << 20, ps))
            {
                pipe.WaitForConnection();
                BinaryReader r = new BinaryReader(pipe); BinaryWriter wr = new BinaryWriter(pipe);
                IntPtr desk = IntPtr.Zero;
                try
                {
                    while (pipe.IsConnected)
                    {
                        int op = pipe.ReadByte();
                        if (op < 0) break;
                        desk = FollowInputDesktop(desk);
                        if (op == 'G')
                        {
                            int w = r.ReadInt32(), h = r.ReadInt32();
                            byte[] img = null; int sw = 0, sh = 0;
                            try { img = GrabRaw(ref w, ref h, out sw, out sh); } catch (Exception ex) { SysLog("yakalama: " + ex.Message); }
                            if (img == null) { wr.Write(0); wr.Write(0); wr.Write(0); wr.Write(0); }
                            else { wr.Write(sw); wr.Write(sh); wr.Write(w); wr.Write(h); wr.Write(img); }
                        }
                        else if (op == 'I')
                        {
                            int k = r.ReadInt32(), x = r.ReadInt32(), y = r.ReadInt32(), b = r.ReadInt32(), d = r.ReadInt32(), vk = r.ReadInt32();
                            switch (k)
                            {
                                case 0: Native.MouseMove(x, y); break;
                                case 1: Native.MouseMove(x, y); Native.MouseButton(b, true); break;
                                case 2: Native.MouseMove(x, y); Native.MouseButton(b, false); break;
                                case 3: Native.Wheel(d); break;
                                case 4: Native.Key(vk, true); break;
                                case 5: Native.Key(vk, false); break;
                            }
                            wr.Write(0);
                        }
                        else if (op == 'S')
                        {
                            int ok = 1;
                            try { SendSAS(false); SysLog("Ctrl+Alt+Del gonderildi"); } catch (Exception ex) { ok = 0; SysLog("Ctrl+Alt+Del: " + ex.Message); }
                            wr.Write(ok);
                        }
                        else if (op == 'D')
                        {
                            wr.Write(string.Equals(desk != IntPtr.Zero ? DesktopName(desk) : "", "Default", StringComparison.OrdinalIgnoreCase) ? 0 : 1);
                        }
                        else break;
                        wr.Flush();
                    }
                }
                finally { if (desk != IntPtr.Zero) CloseDesktop(desk); }
            }
        }

        // Is parcacigini o anki giris masaustune (Default / Winlogon) tasir.
        static IntPtr FollowInputDesktop(IntPtr cur)
        {
            IntPtr d = OpenInputDesktop(0, false, MAXIMUM_ALLOWED);
            if (d == IntPtr.Zero) return cur;
            if (cur != IntPtr.Zero && DesktopName(d) == DesktopName(cur)) { CloseDesktop(d); return cur; }
            if (!SetThreadDesktop(d)) { CloseDesktop(d); return cur; }
            if (cur != IntPtr.Zero) CloseDesktop(cur);
            return d;
        }

        static byte[] GrabRaw(ref int w, ref int h, out int sw, out int sh)
        {
            // Screen sinifi gizli pencere acabilir (masaustu degistirmeyi engeller): dogrudan sistem olcusu
            Rectangle b = new Rectangle(0, 0, GetSystemMetrics(0), GetSystemMetrics(1));
            sw = b.Width; sh = b.Height;
            if (w <= 0 || h <= 0) { w = sw; h = sh; }
            using (Bitmap full = new Bitmap(b.Width, b.Height, PixelFormat.Format24bppRgb))
            {
                using (Graphics g = Graphics.FromImage(full)) g.CopyFromScreen(b.Left, b.Top, 0, 0, b.Size, CopyPixelOperation.SourceCopy);
                Bitmap use = full;
                Bitmap small = null;
                if (w != b.Width || h != b.Height)
                {
                    small = new Bitmap(w, h, PixelFormat.Format24bppRgb);
                    using (Graphics g2 = Graphics.FromImage(small)) { g2.InterpolationMode = InterpolationMode.Bilinear; g2.DrawImage(full, 0, 0, w, h); }
                    use = small;
                }
                try
                {
                    BitmapData bd = use.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                    byte[] outp = new byte[w * 3 * h];
                    for (int y = 0; y < h; y++) Marshal.Copy(new IntPtr(bd.Scan0.ToInt64() + (long)y * bd.Stride), outp, y * w * 3, w * 3);
                    use.UnlockBits(bd);
                    return outp;
                }
                finally { if (small != null) small.Dispose(); }
            }
        }

        // ---------------- istemci (programin ekran paylasimi) ----------------
        static readonly object clientLock = new object();
        static NamedPipeClientStream client;
        static DateTime lastTry = DateTime.MinValue, lastCheck = DateTime.MinValue;
        static bool lastForeign;

        static NamedPipeClientStream Client()
        {
            if (client != null && client.IsConnected) return client;
            if (client != null) { try { client.Dispose(); } catch { } client = null; }
            if ((DateTime.UtcNow - lastTry).TotalSeconds < 3) return null;
            lastTry = DateTime.UtcNow;
            try
            {
                NamedPipeClientStream c = new NamedPipeClientStream(".", PipePrefix + Process.GetCurrentProcess().SessionId, PipeDirection.InOut);
                c.Connect(300);
                client = c;
                Updater.Log("kilit ekrani yardimcisina baglanildi");
                return c;
            }
            catch { return null; }
        }

        static void Drop() { try { if (client != null) client.Dispose(); } catch { } client = null; }

        // Giris masaustu bu programin erisemedigi bir masaustu mu (kilit ekrani, UAC)? 400 ms onbellekli.
        public static bool Foreign
        {
            get
            {
                if ((DateTime.UtcNow - lastCheck).TotalMilliseconds < 400) return lastForeign;
                lastCheck = DateTime.UtcNow;
                IntPtr d = OpenInputDesktop(0, false, DESKTOP_READOBJECTS);
                if (d == IntPtr.Zero) lastForeign = true;
                else { lastForeign = !string.Equals(DesktopName(d), "Default", StringComparison.OrdinalIgnoreCase); CloseDesktop(d); }
                return lastForeign;
            }
        }

        // Yardimcidan goruntu; yoksa null. sw/sh: gercek ekran boyutu.
        public static Bitmap Grab(int w, int h, out int sw, out int sh)
        {
            sw = 0; sh = 0;
            lock (clientLock)
            {
                NamedPipeClientStream c = Client();
                if (c == null) return null;
                try
                {
                    BinaryWriter wr = new BinaryWriter(c); BinaryReader r = new BinaryReader(c);
                    wr.Write((byte)'G'); wr.Write(w); wr.Write(h); wr.Flush();
                    sw = r.ReadInt32(); sh = r.ReadInt32(); int gw = r.ReadInt32(), gh = r.ReadInt32();
                    if (sw <= 0) return null;
                    byte[] px = r.ReadBytes(gw * gh * 3);
                    if (px.Length != gw * gh * 3) { Drop(); return null; }
                    Bitmap bm = new Bitmap(gw, gh, PixelFormat.Format24bppRgb);
                    BitmapData bd = bm.LockBits(new Rectangle(0, 0, gw, gh), ImageLockMode.WriteOnly, PixelFormat.Format24bppRgb);
                    for (int y = 0; y < gh; y++) Marshal.Copy(px, y * gw * 3, new IntPtr(bd.Scan0.ToInt64() + (long)y * bd.Stride), gw * 3);
                    bm.UnlockBits(bd);
                    return bm;
                }
                catch { Drop(); return null; }
            }
        }

        // e: mm md mu wh kd ku. false: yardimci yok.
        public static bool Input(string e, int x, int y, int b, int d, int vk)
        {
            int k = Array.IndexOf(new string[] { "mm", "md", "mu", "wh", "kd", "ku" }, e);
            if (k < 0) return true;
            lock (clientLock)
            {
                NamedPipeClientStream c = Client();
                if (c == null) return false;
                try
                {
                    BinaryWriter wr = new BinaryWriter(c);
                    wr.Write((byte)'I'); wr.Write(k); wr.Write(x); wr.Write(y); wr.Write(b); wr.Write(d); wr.Write(vk); wr.Flush();
                    new BinaryReader(c).ReadInt32();
                    return true;
                }
                catch { Drop(); return false; }
            }
        }

        // Ctrl+Alt+Del. null: yardimci yok, true/false: sonuc
        public static bool? Sas()
        {
            lock (clientLock)
            {
                NamedPipeClientStream c = Client();
                if (c == null) return null;
                try
                {
                    BinaryWriter wr = new BinaryWriter(c);
                    wr.Write((byte)'S'); wr.Flush();
                    return new BinaryReader(c).ReadInt32() == 1;
                }
                catch { Drop(); return null; }
            }
        }
    }
}
