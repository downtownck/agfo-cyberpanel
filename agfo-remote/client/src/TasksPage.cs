// AGFO Remote istemcisi - "İşler" sayfasi (AGFO İşler / Vikunja).
// Hesap bir kez kullanici adi ve parola ile baglanir; program kendi API anahtarini olusturup saklar
// (parola saklanmaz). Size atanan acik isler listelenir, yeni is eklenir, isler tamamlanir;
// size yeni bir is atandiginda bildirim gelir.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace AgfoRemote
{
    internal partial class MainWindow
    {
        string tasksUrl;                       // sunucunun bildirdigi adres (bos: ozellik kapali)
        Dictionary<string, object> tasksAcc;   // {url, token, user, user_id}
        StackPanel tasksBody, tasksList;
        TextBlock tasksState, tasksErr;
        Pill tasksMineBtn, tasksAllBtn;
        bool tasksMine = true;
        List<Dictionary<string, object>> tasksItems = new List<Dictionary<string, object>>();
        Dictionary<long, string> tasksProjects = new Dictionary<long, string>();
        string tasksProjKey = "";
        DispatcherTimer tasksTimer;
        bool tasksSeeded;
        HashSet<long> tasksSeen = new HashSet<long>();
        bool tasksOpenOnBalloon;

        static string TasksFile { get { return Path.Combine(Config.Dir, "is.json"); } }
        static string TasksSeenFile { get { return Path.Combine(Config.Dir, "is-gorulen.txt"); } }

        void LoadTasksAcc()
        {
            try { tasksAcc = Json.Parse(File.ReadAllText(TasksFile)); } catch { tasksAcc = null; }
            if (tasksAcc != null && string.IsNullOrEmpty(Json.Str(tasksAcc, "token"))) tasksAcc = null;
            try { foreach (string l in File.ReadAllLines(TasksSeenFile)) { long v; if (long.TryParse(l.Trim(), out v)) tasksSeen.Add(v); } tasksSeeded = tasksSeen.Count > 0; } catch { }
        }

        void SaveTasksAcc()
        {
            try
            {
                if (tasksAcc == null) { if (File.Exists(TasksFile)) File.Delete(TasksFile); }
                else File.WriteAllText(TasksFile, Json.Write(tasksAcc));
            }
            catch { }
        }

        // hub "welcome" ile adres bildirir
        void SetTasksUrl(string url)
        {
            url = (url ?? "").TrimEnd('/');
            tasksUrl = url.Length > 0 ? url : null;
            navs["tasks"].Visibility = tasksUrl != null ? Visibility.Visible : Visibility.Collapsed;
            if (tasksUrl == null) return;
            if (tasksAcc != null && Json.Str(tasksAcc, "url") != tasksUrl) { tasksAcc = null; SaveTasksAcc(); }
            if (tasksTimer == null)
            {
                tasksTimer = new DispatcherTimer(); tasksTimer.Interval = TimeSpan.FromSeconds(60);
                tasksTimer.Tick += delegate { if (tasksAcc != null) LoadTasks(false); };
                tasksTimer.Start();
            }
            RefreshTasksPage();
            if (tasksAcc != null) LoadTasks(false);
        }

        // ---------------- HTTP ----------------
        sealed class ApiResult { public int Status; public string Body; public string Error; }

        static ApiResult Api(string baseUrl, string method, string path, object body, string token)
        {
            ApiResult r = new ApiResult();
            try
            {
                HttpWebRequest q = (HttpWebRequest)WebRequest.Create(baseUrl + "/api/v1" + path);
                q.Method = method; q.Timeout = 20000; q.ReadWriteTimeout = 20000;
                q.Accept = "application/json"; q.UserAgent = "AGFO Remote " + Program.Version;
                if (token != null) q.Headers["Authorization"] = "Bearer " + token;
                if (body != null)
                {
                    byte[] b = Encoding.UTF8.GetBytes(Json.Write(body));
                    q.ContentType = "application/json"; q.ContentLength = b.Length;
                    using (Stream s = q.GetRequestStream()) s.Write(b, 0, b.Length);
                }
                using (HttpWebResponse w = (HttpWebResponse)q.GetResponse())
                using (StreamReader rd = new StreamReader(w.GetResponseStream(), Encoding.UTF8))
                { r.Status = (int)w.StatusCode; r.Body = rd.ReadToEnd(); }
            }
            catch (WebException ex)
            {
                HttpWebResponse w = ex.Response as HttpWebResponse;
                if (w != null)
                {
                    r.Status = (int)w.StatusCode;
                    try { using (StreamReader rd = new StreamReader(w.GetResponseStream(), Encoding.UTF8)) r.Body = rd.ReadToEnd(); } catch { }
                }
                else r.Error = ex.Message;
            }
            catch (Exception ex) { r.Error = ex.Message; }
            return r;
        }

        static string ApiMessage(ApiResult r)
        {
            if (r.Error != null) return "Sunucuya ulaşılamadı";
            try { string m = Json.Str(Json.Parse(r.Body), "message"); if (!string.IsNullOrEmpty(m)) return m; } catch { }
            return "Hata " + r.Status;
        }

        void Bg(ThreadStart work)
        {
            Thread t = new Thread(work); t.IsBackground = true; t.Start();
        }

        void OnUi(Action a) { try { Dispatcher.BeginInvoke(a); } catch { } }

        // ---------------- hesap baglama ----------------
        void ConnectTasks(string user, string pass)
        {
            string url = tasksUrl;
            if (url == null) return;
            tasksErr.Text = "Bağlanıyor…";
            Bg(delegate
            {
                ApiResult lg = Api(url, "POST", "/login", Json.Make("username", user, "password", pass, "long_token", false), null);
                if (lg.Status != 200)
                {
                    string msg = lg.Status == 403 || lg.Status == 401 || lg.Status == 412 ? "Kullanıcı adı ya da şifre hatalı" : ApiMessage(lg);
                    OnUi(delegate { tasksErr.Text = msg; });
                    return;
                }
                string jwt = Json.Str(Json.Parse(lg.Body), "token");
                Dictionary<string, object> perm = Json.Make(
                    "tasks", new List<object> { "read_all", "read_one", "create", "update" },
                    "projects", new List<object> { "read_all", "read_one" },
                    "tasks_assignees", new List<object> { "create", "read_all" },
                    "other", new List<object> { "user" });
                string title = "AGFO Remote · " + Environment.MachineName;
                ApiResult tk = Api(url, "PUT", "/tokens", Json.Make("title", title, "permissions", perm,
                    "expires_at", DateTime.UtcNow.AddYears(10).ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture)), jwt);
                if (tk.Status != 200 && tk.Status != 201) { string msg = ApiMessage(tk); OnUi(delegate { tasksErr.Text = "Anahtar oluşturulamadı: " + msg; }); return; }
                string token = Json.Str(Json.Parse(tk.Body), "token");
                ApiResult me = Api(url, "GET", "/user", null, token);
                Dictionary<string, object> u = me.Status == 200 ? Json.Parse(me.Body) : null;
                OnUi(delegate
                {
                    tasksAcc = Json.Make("url", url, "token", token, "user", u != null ? Json.Str(u, "username") : user,
                        "name", u != null ? Json.Str(u, "name") : "", "user_id", u != null ? Json.Int(u, "id") : 0);
                    SaveTasksAcc();
                    tasksSeen.Clear(); tasksSeeded = false;
                    Updater.Log("is takibi hesabi baglandi: " + Json.Str(tasksAcc, "user"));
                    RefreshTasksPage();
                    LoadTasks(true);
                });
            });
        }

        void DisconnectTasks()
        {
            tasksAcc = null; SaveTasksAcc();
            tasksItems.Clear(); tasksSeen.Clear(); tasksSeeded = false;
            try { if (File.Exists(TasksSeenFile)) File.Delete(TasksSeenFile); } catch { }
            RefreshTasksPage();
        }

        // ---------------- veri ----------------
        static DateTime? Due(Dictionary<string, object> t)
        {
            string s = Json.Str(t, "due_date");
            DateTime d;
            if (string.IsNullOrEmpty(s) || s.StartsWith("0001")) return null;
            if (DateTime.TryParse(s, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out d)) return d.ToLocalTime();
            return null;
        }

        static long Lng(Dictionary<string, object> m, string k)
        {
            object o; if (m == null || !m.TryGetValue(k, out o) || o == null) return 0;
            try { return Convert.ToInt64(o, CultureInfo.InvariantCulture); } catch { return 0; }
        }

        void LoadTasks(bool show)
        {
            Dictionary<string, object> acc = tasksAcc;
            if (acc == null) return;
            string url = Json.Str(acc, "url"), token = Json.Str(acc, "token"), user = Json.Str(acc, "user");
            bool mine = tasksMine;
            if (show && tasksState != null) tasksState.Text = "Yükleniyor…";
            Bg(delegate
            {
                ApiResult pr = Api(url, "GET", "/projects?per_page=200", null, token);
                string flt = "done = false";
                ApiResult my = Api(url, "GET", "/tasks?per_page=200&filter=" + Uri.EscapeDataString(flt + " && assignees in " + user), null, token);
                ApiResult all = mine ? null : Api(url, "GET", "/tasks?per_page=200&filter=" + Uri.EscapeDataString(flt), null, token);
                OnUi(delegate
                {
                    if (my.Status == 401 || pr.Status == 401)
                    {
                        Updater.Log("is takibi anahtari gecersiz, baglanti kaldirildi");
                        DisconnectTasks();
                        if (tasksErr != null) tasksErr.Text = "Bağlantı geçersiz; yeniden bağlanın";
                        return;
                    }
                    if (my.Status != 200) { if (tasksState != null) tasksState.Text = ApiMessage(my); return; }
                    tasksProjects.Clear();
                    if (pr.Status == 200)
                    {
                        object[] ps = Json.ParseAny(pr.Body) as object[];
                        if (ps != null) foreach (object o in ps) { Dictionary<string, object> p = o as Dictionary<string, object>; if (p != null) tasksProjects[Lng(p, "id")] = Json.Str(p, "title"); }
                    }
                    List<Dictionary<string, object>> mineList = ToList(my.Body);
                    NotifyNewTasks(mineList);
                    tasksItems = mine ? mineList : (all != null && all.Status == 200 ? ToList(all.Body) : mineList);
                    tasksItems.Sort(delegate (Dictionary<string, object> a, Dictionary<string, object> b)
                    {
                        DateTime? da = Due(a), db = Due(b);
                        if (da.HasValue != db.HasValue) return da.HasValue ? -1 : 1;
                        if (da.HasValue && da.Value != db.Value) return da.Value.CompareTo(db.Value);
                        return Lng(b, "id").CompareTo(Lng(a, "id"));
                    });
                    string key = string.Join(",", new List<string>(Array.ConvertAll(new List<long>(tasksProjects.Keys).ToArray(), x => x.ToString())).ToArray());
                    if (key != tasksProjKey) { tasksProjKey = key; RefreshTasksPage(); }   // proje listesi degisti: "Yeni iş" kutusu yenilensin
                    else RenderTasks();
                });
            });
        }

        static List<Dictionary<string, object>> ToList(string body)
        {
            List<Dictionary<string, object>> l = new List<Dictionary<string, object>>();
            object[] a = Json.ParseAny(body) as object[];
            if (a != null) foreach (object o in a) { Dictionary<string, object> t = o as Dictionary<string, object>; if (t != null) l.Add(t); }
            return l;
        }

        void NotifyNewTasks(List<Dictionary<string, object>> mine)
        {
            List<Dictionary<string, object>> fresh = new List<Dictionary<string, object>>();
            foreach (Dictionary<string, object> t in mine) { long id = Lng(t, "id"); if (!tasksSeen.Contains(id)) { tasksSeen.Add(id); fresh.Add(t); } }
            try { List<string> ls = new List<string>(); foreach (long v in tasksSeen) ls.Add(v.ToString()); File.WriteAllLines(TasksSeenFile, ls.ToArray()); } catch { }
            if (!tasksSeeded) { tasksSeeded = true; return; }   // ilk yukleme: var olanlar icin bildirim yok
            if (fresh.Count == 0) return;
            string text = fresh.Count == 1 ? Json.Str(fresh[0], "title") : fresh.Count + " yeni iş";
            try
            {
                tasksOpenOnBalloon = true;
                tray.ShowBalloonTip(8000, "Size yeni iş atandı", text, System.Windows.Forms.ToolTipIcon.Info);
            }
            catch { }
        }

        void CompleteTask(Dictionary<string, object> t)
        {
            Dictionary<string, object> acc = tasksAcc;
            if (acc == null) return;
            long id = Lng(t, "id");
            Dictionary<string, object> copy = new Dictionary<string, object>(t);
            copy["done"] = true;
            tasksItems.Remove(t); RenderTasks();
            Bg(delegate
            {
                ApiResult r = Api(Json.Str(acc, "url"), "POST", "/tasks/" + id, copy, Json.Str(acc, "token"));
                OnUi(delegate
                {
                    if (r.Status == 200) SetStatus("İş tamamlandı: " + Json.Str(t, "title"), true);
                    else SetStatus("İş tamamlanamadı: " + ApiMessage(r), false);
                    LoadTasks(false);
                });
            });
        }

        void AddTask(string title, DateTime? due, long projectId, bool assignMe)
        {
            Dictionary<string, object> acc = tasksAcc;
            if (acc == null || title.Trim().Length == 0) return;
            Dictionary<string, object> body = Json.Make("title", title.Trim());
            if (due.HasValue)
            {
                DateTime d = due.Value.Date.AddHours(18);   // gun sonu (yerel 18:00)
                body["due_date"] = d.ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture);
            }
            int uid = Json.Int(acc, "user_id");
            Bg(delegate
            {
                ApiResult r = Api(Json.Str(acc, "url"), "PUT", "/projects/" + projectId + "/tasks", body, Json.Str(acc, "token"));
                if ((r.Status == 200 || r.Status == 201) && assignMe && uid > 0)
                {
                    long tid = Lng(Json.Parse(r.Body), "id");
                    Api(Json.Str(acc, "url"), "PUT", "/tasks/" + tid + "/assignees", Json.Make("user_id", uid), Json.Str(acc, "token"));
                    OnUi(delegate { tasksSeen.Add(tid); });   // kendi ekledigi is icin bildirim cikmasin
                }
                OnUi(delegate
                {
                    if (r.Status == 200 || r.Status == 201) SetStatus("İş eklendi", true);
                    else SetStatus("İş eklenemedi: " + ApiMessage(r), false);
                    LoadTasks(false);
                });
            });
        }

        void OpenInBrowser(string path)
        {
            string url = (tasksAcc != null ? Json.Str(tasksAcc, "url") : tasksUrl) + path;
            try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(url) { UseShellExecute = true }); } catch { }
        }

        // ---------------- arayuz ----------------
        FrameworkElement BuildTasks()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);
            Border hero = new Border(); hero.Background = T.Purple; hero.CornerRadius = new CornerRadius(14); hero.Padding = new Thickness(26, 22, 26, 22);
            hero.Effect = T.Shadow(); hero.Margin = new Thickness(0, 0, 0, 22);
            DockPanel hd = new DockPanel();
            Pill web = new Pill("Tarayıcıda aç", "", "hot"); web.Padding = new Thickness(18, 9, 18, 10); web.VerticalAlignment = VerticalAlignment.Center;
            web.Click += delegate { OpenInBrowser("/"); };
            hd.Children.Add(web); DockPanel.SetDock(web, Dock.Right);
            Pill rf = new Pill("Yenile", "", "side"); rf.Margin = new Thickness(0, 0, 8, 0); rf.VerticalAlignment = VerticalAlignment.Center;
            rf.Click += delegate { LoadTasks(true); };
            hd.Children.Add(rf); DockPanel.SetDock(rf, Dock.Right);
            StackPanel ht = new StackPanel();
            ht.Children.Add(T.Tx("İşler", 26, Brushes.White, true));
            tasksState = T.Tx("", 14, T.BA(215, 0xffffff), false);
            ht.Children.Add(tasksState);
            hd.Children.Add(ht);
            hero.Child = hd;
            s.Children.Add(hero);
            tasksBody = new StackPanel();
            s.Children.Add(tasksBody);
            return Scroll(s);
        }

        void RefreshTasksPage()
        {
            if (tasksBody == null) return;
            tasksBody.Children.Clear();
            tasksErr = T.Tx("", 13, T.Hot, false); tasksErr.Margin = new Thickness(0, 10, 0, 0); tasksErr.TextWrapping = TextWrapping.Wrap;
            if (tasksAcc == null)
            {
                tasksState.Text = "Hesabınızı bağlayın";
                StackPanel f = new StackPanel(); f.MaxWidth = 420; f.HorizontalAlignment = HorizontalAlignment.Left;
                f.Children.Add(T.Caps("Kullanıcı adı", T.Dim));
                Field uf = new Field("Kullanıcı adı"); uf.Margin = new Thickness(0, 4, 0, 12);
                f.Children.Add(uf);
                f.Children.Add(T.Caps("Şifre", T.Dim));
                Border pb = new Border(); pb.CornerRadius = new CornerRadius(8); pb.BorderThickness = new Thickness(1); pb.BorderBrush = T.Line; pb.Background = Brushes.White;
                pb.Margin = new Thickness(0, 4, 0, 14);
                PasswordBox pw = new PasswordBox(); pw.BorderThickness = new Thickness(0); pw.Background = Brushes.Transparent; pw.FontSize = 14; pw.Padding = new Thickness(8, 6, 8, 7);
                pb.Child = pw;
                f.Children.Add(pb);
                Pill go = new Pill("Bağlan", "", "blue"); go.HorizontalAlignment = HorizontalAlignment.Left;
                go.Click += delegate { ConnectTasks(uf.Box.Text.Trim(), pw.Password); pw.Clear(); };
                pw.KeyDown += delegate (object o, KeyEventArgs e) { if (e.Key == Key.Enter) { ConnectTasks(uf.Box.Text.Trim(), pw.Password); pw.Clear(); } };
                f.Children.Add(go);
                f.Children.Add(tasksErr);
                tasksBody.Children.Add(T.Section("", "Hesap", T.Accent, f, null));
                return;
            }

            string who = Json.Str(tasksAcc, "name"); if (string.IsNullOrEmpty(who)) who = Json.Str(tasksAcc, "user");
            tasksState.Text = who;

            // yeni is
            StackPanel nw = new StackPanel();
            DockPanel row = new DockPanel();
            Pill add = new Pill("Ekle", "", "blue"); add.Margin = new Thickness(8, 0, 0, 0); add.VerticalAlignment = VerticalAlignment.Center;
            row.Children.Add(add); DockPanel.SetDock(add, Dock.Right);
            DatePicker dp = new DatePicker(); dp.Width = 140; dp.Margin = new Thickness(8, 0, 0, 0); dp.VerticalAlignment = VerticalAlignment.Center;
            dp.FontSize = 13.5;
            row.Children.Add(dp); DockPanel.SetDock(dp, Dock.Right);
            ComboBox pj = new ComboBox(); pj.Width = 170; pj.Margin = new Thickness(8, 0, 0, 0); pj.VerticalAlignment = VerticalAlignment.Center; pj.FontSize = 13.5;
            foreach (KeyValuePair<long, string> p in tasksProjects) { ComboBoxItem ci = new ComboBoxItem(); ci.Content = p.Value; ci.Tag = p.Key; pj.Items.Add(ci); }
            if (pj.Items.Count > 0) pj.SelectedIndex = 0;
            row.Children.Add(pj); DockPanel.SetDock(pj, Dock.Right);
            Field tf = new Field("Yeni iş");
            row.Children.Add(tf);
            Action doAdd = delegate
            {
                ComboBoxItem sel = pj.SelectedItem as ComboBoxItem;
                if (sel == null || tf.Box.Text.Trim().Length == 0) return;
                AddTask(tf.Box.Text, dp.SelectedDate, (long)sel.Tag, true);
                tf.Box.Text = ""; dp.SelectedDate = null;
            };
            add.Click += delegate { doAdd(); };
            tf.Box.KeyDown += delegate (object o, KeyEventArgs e) { if (e.Key == Key.Enter) doAdd(); };
            nw.Children.Add(row);
            Border nb = T.Section("", "Yeni iş", T.Violet, nw, null); nb.Margin = new Thickness(0, 0, 0, 22);
            tasksBody.Children.Add(nb);

            // liste
            StackPanel sw = new StackPanel(); sw.Orientation = Orientation.Horizontal;
            tasksMineBtn = new Pill("Bana atananlar", "", tasksMine ? "blue" : "outline");
            tasksAllBtn = new Pill("Tümü", "", tasksMine ? "outline" : "blue"); tasksAllBtn.Margin = new Thickness(6, 0, 0, 0);
            tasksMineBtn.Click += delegate { tasksMine = true; tasksMineBtn.SetKind("blue"); tasksAllBtn.SetKind("outline"); LoadTasks(true); };
            tasksAllBtn.Click += delegate { tasksMine = false; tasksAllBtn.SetKind("blue"); tasksMineBtn.SetKind("outline"); LoadTasks(true); };
            sw.Children.Add(tasksMineBtn); sw.Children.Add(tasksAllBtn);
            tasksList = new StackPanel(); tasksList.Margin = new Thickness(-12, 0, -12, 0);
            Border lb = T.Section("", "Açık işler", T.Accent, tasksList, sw); lb.Margin = new Thickness(0, 0, 0, 22);
            tasksBody.Children.Add(lb);

            Pill un = new Pill("Bağlantıyı kaldır", "", "ghost"); un.HorizontalAlignment = HorizontalAlignment.Left;
            un.Click += delegate { DisconnectTasks(); };
            tasksBody.Children.Add(un);
            RenderTasks();
        }

        void RenderTasks()
        {
            if (tasksList == null || tasksAcc == null) return;
            tasksList.Children.Clear();
            tasksState.Text = (Json.Str(tasksAcc, "name").Length > 0 ? Json.Str(tasksAcc, "name") : Json.Str(tasksAcc, "user")) + " · " + tasksItems.Count + " açık iş";
            DateTime today = DateTime.Today;
            foreach (Dictionary<string, object> t in tasksItems)
            {
                Dictionary<string, object> tt = t;
                DockPanel d = new DockPanel();
                Pill ok = new Pill("", "", "outline"); ok.Padding = new Thickness(9, 6, 9, 6); ok.ToolTip = "Tamamla";
                ok.Margin = new Thickness(0, 0, 12, 0); ok.VerticalAlignment = VerticalAlignment.Center;
                ok.Click += delegate { CompleteTask(tt); };
                d.Children.Add(ok); DockPanel.SetDock(ok, Dock.Left);
                DateTime? due = Due(t);
                if (due.HasValue)
                {
                    bool late = due.Value.Date < today, soon = due.Value.Date == today;
                    Border bd = T.Badge(due.Value.ToString("d MMM", new CultureInfo("tr-TR")), late ? (Brush)T.Hot : soon ? (Brush)T.Accent : T.Dim, T.BA(18, late ? 0xff3d7fu : 0x5b6b8cu));
                    bd.VerticalAlignment = VerticalAlignment.Center; bd.Margin = new Thickness(8, 0, 0, 0);
                    d.Children.Add(bd); DockPanel.SetDock(bd, Dock.Right);
                }
                StackPanel tx = new StackPanel(); tx.VerticalAlignment = VerticalAlignment.Center;
                TextBlock ttl = T.Tx(Json.Str(t, "title"), 14.5, T.Ink, true); ttl.TextTrimming = TextTrimming.CharacterEllipsis;
                tx.Children.Add(ttl);
                string proj; tasksProjects.TryGetValue(Lng(t, "project_id"), out proj);
                List<string> who = new List<string>();
                object[] asg = null; object ao; if (t.TryGetValue("assignees", out ao)) asg = ao as object[];
                if (asg != null) foreach (object o in asg) { Dictionary<string, object> u = o as Dictionary<string, object>; if (u != null) who.Add(Json.Str(u, "name").Length > 0 ? Json.Str(u, "name") : Json.Str(u, "username")); }
                string sub = (proj ?? "") + (who.Count > 0 ? " · " + string.Join(", ", who.ToArray()) : "");
                if (sub.Length > 0) tx.Children.Add(T.Tx(sub, 12.5, T.Dim, false));
                d.Children.Add(tx);
                Row r = new Row(d);
                r.MouseLeftButtonUp += delegate (object o, MouseButtonEventArgs e) { if (!ok.IsMouseOver) OpenInBrowser("/tasks/" + Lng(tt, "id")); };
                tasksList.Children.Add(r);
            }
            if (tasksItems.Count == 0) { TextBlock e = T.Tx(tasksMine ? "Size atanmış açık iş yok" : "Açık iş yok", 14, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4); tasksList.Children.Add(e); }
        }
    }
}
