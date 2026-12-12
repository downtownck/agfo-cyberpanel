// AGFO Remote istemcisi - Pano sayfasinda gomulu tarayici (Microsoft Edge WebView2).
// Web Pano ve Gorevler ekranlari program penceresinin icinde acilir. WebView2 kutuphaneleri
// derlemeye eklenmez: is sunucusunun /agfo/webview/ adresinden indirilir ve calisirken yuklenir.
// Kutuphane ya da Edge WebView2 calisma ortami yoksa eski (yerel) Pano sayfasi kullanilir.
// Oturum: programin Pano anahtari tarayiciya, tarayicida yapilan giris de programa aktarilir.
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;

namespace AgfoRemote
{
    internal partial class MainWindow
    {
        static readonly string[] WvFiles = {
            "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.Wpf.dll",
            "runtimes/win-x64/native/WebView2Loader.dll", "runtimes/win-x86/native/WebView2Loader.dll",
            "runtimes/win-arm64/native/WebView2Loader.dll" };

        Grid tasksHost;              // Pano sayfasinin kabi
        FrameworkElement tasksNative; // yerel Pano sayfasi (yedek)
        FrameworkElement wv;         // WebView2 denetimi
        object wvCore;               // CoreWebView2
        Type wvCoreType;
        bool wvTried;
        string wvPending;            // tarayici hazir olunca acilacak adres

        static string WvDir { get { return Path.Combine(Config.Dir, "webview"); } }

        FrameworkElement WrapTasks(FrameworkElement native)
        {
            tasksNative = native;
            tasksHost = new Grid();
            tasksHost.Children.Add(native);
            return tasksHost;
        }

        bool WebPanoReady { get { return wvCore != null; } }

        void EnsureWebPano()
        {
            if (wvTried || tasksUrl == null) return;
            wvTried = true;
            string baseUrl = tasksUrl;
            Bg(delegate
            {
                string err = WvPrepare(baseUrl);
                OnUi(delegate
                {
                    if (err != null) { Updater.Log("pano tarayici kullanilamiyor: " + err); wvTried = false; return; }   // sayfa yeniden acilinca tekrar denenir
                    try { WvCreate(); }
                    catch (Exception ex) { Updater.Log("pano tarayici acilamadi: " + Inner(ex).Message); WvDrop(); }
                });
            });
        }

        static Exception Inner(Exception e) { while (e is TargetInvocationException && e.InnerException != null) e = e.InnerException; return e; }

        // Kutuphaneleri indirir (surum degistiyse yeniler). Hata metni ya da null doner.
        static string WvPrepare(string baseUrl)
        {
            try
            {
                string dir = WvDir;
                string remoteVer;
                using (WebClient wc = new WebClient())
                {
                    wc.Headers[HttpRequestHeader.CacheControl] = "no-cache";
                    try { remoteVer = wc.DownloadString(baseUrl + "/agfo/webview/surum.txt").Trim(); }
                    catch (Exception ex) { return "sunucuda kutuphane yok (" + ex.Message + ")"; }
                    string verFile = Path.Combine(dir, "surum.txt");
                    string localVer = File.Exists(verFile) ? File.ReadAllText(verFile).Trim() : "";
                    bool all = true;
                    foreach (string f in WvFiles) if (!File.Exists(Path.Combine(dir, f.Replace('/', '\\')))) all = false;
                    if (all && localVer == remoteVer) return null;
                    foreach (string f in WvFiles)
                    {
                        string dest = Path.Combine(dir, f.Replace('/', '\\'));
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        string tmp = dest + ".indir";
                        wc.DownloadFile(baseUrl + "/agfo/webview/" + f, tmp);
                        if (File.Exists(dest)) File.Delete(dest);
                        File.Move(tmp, dest);
                    }
                    File.WriteAllText(verFile, remoteVer);
                    Updater.Log("pano tarayici kutuphanesi indirildi " + remoteVer);
                }
                return null;
            }
            catch (Exception ex) { return ex.Message; }
        }

        void WvCreate()
        {
            Assembly core = Assembly.LoadFrom(Path.Combine(WvDir, "Microsoft.Web.WebView2.Core.dll"));
            Assembly wpf = Assembly.LoadFrom(Path.Combine(WvDir, "Microsoft.Web.WebView2.Wpf.dll"));
            Type envT = core.GetType("Microsoft.Web.WebView2.Core.CoreWebView2Environment", true);
            string arch = Environment.Is64BitProcess ? "win-x64" : "win-x86";
            MethodInfo setLoader = envT.GetMethod("SetLoaderDllFolderPath", new Type[] { typeof(string) });
            if (setLoader != null)
            {
                try { setLoader.Invoke(null, new object[] { Path.Combine(WvDir, "runtimes\\" + arch + "\\native") }); }
                catch (Exception ex) { Updater.Log("webview yukleyici: " + Inner(ex).Message); }
            }
            // calisma ortami var mi (yoksa istisna)
            string rt = (string)envT.GetMethod("GetAvailableBrowserVersionString", new Type[] { typeof(string) }).Invoke(null, new object[] { null });
            Updater.Log("pano tarayici: Edge WebView2 " + rt);

            Type wt = wpf.GetType("Microsoft.Web.WebView2.Wpf.WebView2", true);
            FrameworkElement w = (FrameworkElement)Activator.CreateInstance(wt);
            Type cpT = wpf.GetType("Microsoft.Web.WebView2.Wpf.CoreWebView2CreationProperties", true);
            object cp = Activator.CreateInstance(cpT);
            cpT.GetProperty("UserDataFolder").SetValue(cp, Path.Combine(Config.Dir, "webview-veri"), null);
            cpT.GetProperty("Language").SetValue(cp, "tr-TR", null);
            wt.GetProperty("CreationProperties").SetValue(w, cp, null);
            EventInfo ev = wt.GetEvent("CoreWebView2InitializationCompleted");
            ev.AddEventHandler(w, Delegate.CreateDelegate(ev.EventHandlerType, this, GetType().GetMethod("WvInitDone", BindingFlags.Instance | BindingFlags.NonPublic)));
            wv = w;
            w.Visibility = Visibility.Hidden;
            tasksHost.Children.Add(w);
            wt.GetMethod("EnsureCoreWebView2Async", new Type[] { envT }).Invoke(w, new object[] { null });
        }

        void WvDrop()
        {
            try { if (wv != null) { tasksHost.Children.Remove(wv); IDisposable d = wv as IDisposable; if (d != null) d.Dispose(); } } catch { }
            wv = null; wvCore = null;
            tasksNative.Visibility = Visibility.Visible;
        }

        void WvInitDone(object sender, EventArgs e)
        {
            try
            {
                bool ok = (bool)e.GetType().GetProperty("IsSuccess").GetValue(e, null);
                if (!ok)
                {
                    Exception ie = e.GetType().GetProperty("InitializationException").GetValue(e, null) as Exception;
                    Updater.Log("pano tarayici baslatilamadi: " + (ie != null ? ie.Message : "?"));
                    WvDrop();
                    return;
                }
                wvCore = wv.GetType().GetProperty("CoreWebView2").GetValue(wv, null);
                wvCoreType = wvCore.GetType();
                // programin hesabi tarayicida oturum yoksa kullanilir
                string script = "(function(){try{if(location.origin!==" + JsStr(Origin(tasksUrl)) + ")return;";
                if (tasksAcc != null && Json.Int(tasksAcc, "web") == 1)
                    script += "if(!localStorage.getItem('agfoPano')&&!localStorage.getItem('agfoCikis'))localStorage.setItem('agfoPano',JSON.stringify({token:" + JsStr(Json.Str(tasksAcc, "token")) + "}));";
                script += "document.documentElement.classList.add('agfo-remote');}catch(e){}})();";
                wvCoreType.GetMethod("AddScriptToExecuteOnDocumentCreatedAsync").Invoke(wvCore, new object[] { script });
                EventInfo nc = wvCoreType.GetEvent("NavigationCompleted");
                nc.AddEventHandler(wvCore, Delegate.CreateDelegate(nc.EventHandlerType, this, GetType().GetMethod("WvNavDone", BindingFlags.Instance | BindingFlags.NonPublic)));
                EventInfo nw = wvCoreType.GetEvent("NewWindowRequested");
                nw.AddEventHandler(wvCore, Delegate.CreateDelegate(nw.EventHandlerType, this, GetType().GetMethod("WvNewWindow", BindingFlags.Instance | BindingFlags.NonPublic)));
                Navigate(wvPending ?? (tasksUrl + "/pano/"));
                wvPending = null;
                wv.Visibility = Visibility.Visible;
                tasksNative.Visibility = Visibility.Collapsed;
            }
            catch (Exception ex) { Updater.Log("pano tarayici: " + Inner(ex).Message); WvDrop(); }
        }

        // Pano disindaki baglantilar varsayilan tarayicida, Pano/Gorevler bu pencerede acilir
        void WvNewWindow(object sender, EventArgs e)
        {
            try
            {
                string uri = (string)e.GetType().GetProperty("Uri").GetValue(e, null);
                e.GetType().GetProperty("Handled").SetValue(e, true, null);
                if (Origin(uri) == Origin(tasksUrl)) Navigate(uri);
                else System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(uri) { UseShellExecute = true });
            }
            catch { }
        }

        // tarayicida giris yapildiysa programin Pano hesabi da baglanir
        void WvNavDone(object sender, EventArgs e)
        {
            if (tasksAcc != null || wvCore == null) return;
            try
            {
                Task<string> t = (Task<string>)wvCoreType.GetMethod("ExecuteScriptAsync").Invoke(wvCore, new object[] { "localStorage.getItem('agfoPano')" });
                string url = tasksUrl;
                t.ContinueWith(delegate (Task<string> r)
                {
                    if (r.IsFaulted || r.IsCanceled) return;
                    string token = null;
                    try
                    {
                        JavaScriptSerializer js = new JavaScriptSerializer();
                        string inner = js.Deserialize<string>(r.Result);
                        if (!string.IsNullOrEmpty(inner)) token = Json.Str(Json.Parse(inner), "token");
                    }
                    catch { }
                    if (string.IsNullOrEmpty(token)) return;
                    ApiResult me = Api(url, "GET", "/user", null, token);
                    if (me.Status != 200) return;
                    Dictionary<string, object> u = Json.Parse(me.Body);
                    OnUi(delegate
                    {
                        if (tasksAcc != null || url != tasksUrl) return;
                        tasksAcc = Json.Make("v", TasksKeyVersion, "web", 1, "url", url, "token", token, "user", Json.Str(u, "username"),
                            "name", Json.Str(u, "name"), "user_id", Json.Int(u, "id"));
                        SaveTasksAcc();
                        tasksSeen.Clear(); tasksSeeded = false;
                        Updater.Log("pano hesabi tarayicidan baglandi: " + Json.Str(tasksAcc, "user"));
                        RefreshTasksPage();
                        LoadTasks(false);
                    });
                });
            }
            catch { }
        }

        void Navigate(string url)
        {
            if (wvCore == null) { wvPending = url; return; }
            try { wvCoreType.GetMethod("Navigate").Invoke(wvCore, new object[] { url }); } catch (Exception ex) { Updater.Log("pano adres: " + Inner(ex).Message); }
        }

        // OpenPano'dan: tarayici varsa programin icinde acar
        bool OpenPanoInside(string url)
        {
            if (wv == null) return false;
            Go("tasks");
            Navigate(url);
            return true;
        }

        static string Origin(string url)
        {
            try { Uri u = new Uri(url); return u.Scheme + "://" + u.Authority; } catch { return ""; }
        }

        static string JsStr(string s)
        {
            return new JavaScriptSerializer().Serialize(s ?? "");
        }
    }
}
