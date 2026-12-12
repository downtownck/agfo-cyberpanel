// AGFO Remote istemcisi - "Pano" sayfasi (AGFO Pano, Vikunja uzerinde).
// Hesap bir kez kullanici adi ve parola ile baglanir; program kendi anahtarini olusturup saklar
// (parola saklanmaz). Size cagrilan konular soz/nabiz durumuyla listelenir, panoya konu asilir,
// goreve cagrildiginizda bildirim gelir. Uzak oturumdan ekran goruntusu bir konuya eklenebilir.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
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
        const int TasksKeyVersion = 2;         // anahtar yetkileri degisince yeniden baglanma istenir
        string tasksUrl;                       // sunucunun bildirdigi adres (bos: ozellik kapali)
        Dictionary<string, object> tasksAcc;   // {v, url, token, user, name, user_id}
        long panoId;                           // "Pano" projesi
        StackPanel tasksBody, tasksList;
        TextBlock tasksState, tasksErr;
        List<Dictionary<string, object>> tasksItems = new List<Dictionary<string, object>>();
        Dictionary<long, List<Dictionary<string, object>>> tasksComments = new Dictionary<long, List<Dictionary<string, object>>>();
        DispatcherTimer tasksTimer;
        bool tasksSeeded;
        HashSet<long> tasksSeen = new HashSet<long>();
        bool tasksOpenOnBalloon;

        static string TasksFile { get { return Path.Combine(Config.Dir, "is.json"); } }
        static string TasksSeenFile { get { return Path.Combine(Config.Dir, "is-gorulen.txt"); } }

        void LoadTasksAcc()
        {
            try { tasksAcc = Json.Parse(File.ReadAllText(TasksFile)); } catch { tasksAcc = null; }
            if (tasksAcc != null && (string.IsNullOrEmpty(Json.Str(tasksAcc, "token")) || Json.Int(tasksAcc, "v") < TasksKeyVersion)) tasksAcc = null;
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
            EnsureWebPano();
        }

        // ---------------- HTTP ----------------
        sealed class ApiResult { public int Status; public string Body; public string Error; }

        static ApiResult Api(string baseUrl, string method, string path, object body, string token)
        {
            return Send(baseUrl, method, path, body != null ? Encoding.UTF8.GetBytes(Json.Write(body)) : null, body != null ? "application/json" : null, token);
        }

        static ApiResult Send(string baseUrl, string method, string path, byte[] data, string contentType, string token)
        {
            ApiResult r = new ApiResult();
            try
            {
                HttpWebRequest q = (HttpWebRequest)WebRequest.Create(baseUrl + "/api/v1" + path);
                q.Method = method; q.Timeout = 30000; q.ReadWriteTimeout = 30000;
                q.Accept = "application/json"; q.UserAgent = "AGFO Remote " + Program.Version;
                if (token != null) q.Headers["Authorization"] = "Bearer " + token;
                if (data != null)
                {
                    q.ContentType = contentType; q.ContentLength = data.Length;
                    using (Stream s = q.GetRequestStream()) s.Write(data, 0, data.Length);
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

        static ApiResult Upload(string baseUrl, string path, string fileName, byte[] file, string token)
        {
            string b = "----agfo" + Guid.NewGuid().ToString("N");
            using (MemoryStream ms = new MemoryStream())
            {
                byte[] head = Encoding.UTF8.GetBytes("--" + b + "\r\nContent-Disposition: form-data; name=\"files\"; filename=\"" + fileName + "\"\r\nContent-Type: image/png\r\n\r\n");
                byte[] tail = Encoding.UTF8.GetBytes("\r\n--" + b + "--\r\n");
                ms.Write(head, 0, head.Length); ms.Write(file, 0, file.Length); ms.Write(tail, 0, tail.Length);
                return Send(baseUrl, "PUT", path, ms.ToArray(), "multipart/form-data; boundary=" + b, token);
            }
        }

        static string ApiMessage(ApiResult r)
        {
            if (r.Error != null) return "Sunucuya ulaşılamadı";
            try { string m = Json.Str(Json.Parse(r.Body), "message"); if (!string.IsNullOrEmpty(m)) return m; } catch { }
            return "Hata " + r.Status;
        }

        static string Html(string text)
        {
            return string.IsNullOrEmpty(text) ? "" : "<p>" + WebUtility.HtmlEncode(text).Replace("\n", "<br>") + "</p>";
        }

        void Bg(ThreadStart work) { Thread t = new Thread(work); t.IsBackground = true; t.Start(); }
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
                    "tasks_comments", new List<object> { "create", "read_all" },
                    "tasks_attachments", new List<object> { "create", "read_all", "read_one" },
                    "tasks_assignees", new List<object> { "create", "read_all", "delete" },
                    "projects", new List<object> { "read_all", "read_one", "projectusers" },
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
                    tasksAcc = Json.Make("v", TasksKeyVersion, "web", 1, "url", url, "token", token, "user", u != null ? Json.Str(u, "username") : user,
                        "name", u != null ? Json.Str(u, "name") : "", "user_id", u != null ? Json.Int(u, "id") : 0);
                    SaveTasksAcc();
                    tasksSeen.Clear(); tasksSeeded = false;
                    Updater.Log("pano hesabi baglandi: " + Json.Str(tasksAcc, "user"));
                    RefreshTasksPage();
                    LoadTasks(true);
                });
            });
        }

        void DisconnectTasks()
        {
            tasksAcc = null; SaveTasksAcc(); panoId = 0;
            tasksItems.Clear(); tasksComments.Clear(); tasksSeen.Clear(); tasksSeeded = false;
            try { if (File.Exists(TasksSeenFile)) File.Delete(TasksSeenFile); } catch { }
            RefreshTasksPage();
        }

        // ---------------- veri ----------------
        static DateTime? ParseDate(string s)
        {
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

        static double Dbl(Dictionary<string, object> m, string k)
        {
            object o; if (m == null || !m.TryGetValue(k, out o) || o == null) return 0;
            try { return Convert.ToDouble(o, CultureInfo.InvariantCulture); } catch { return 0; }
        }

        static List<Dictionary<string, object>> ToList(string body)
        {
            List<Dictionary<string, object>> l = new List<Dictionary<string, object>>();
            object[] a = Json.ParseAny(body) as object[];
            if (a != null) foreach (object o in a) { Dictionary<string, object> t = o as Dictionary<string, object>; if (t != null) l.Add(t); }
            return l;
        }

        static readonly Regex MarkRe = new Regex("<!--agfo:([a-z]+)=([^>]*?)-->");

        // benim sozum (son) ve son hareket zamani
        void Analyze(Dictionary<string, object> t, out DateTime? mySoz, out DateTime? last)
        {
            mySoz = null; last = ParseDate(Json.Str(t, "created"));
            int me = tasksAcc != null ? Json.Int(tasksAcc, "user_id") : 0;
            List<Dictionary<string, object>> cs;
            if (!tasksComments.TryGetValue(Lng(t, "id"), out cs)) return;
            foreach (Dictionary<string, object> c in cs)
            {
                DateTime? ct = ParseDate(Json.Str(c, "created"));
                if (ct.HasValue && (!last.HasValue || ct.Value > last.Value)) last = ct;
                bool mine = Json.Int(Json.Obj(c, "author"), "id") == me;
                foreach (Match m in MarkRe.Matches(Json.Str(c, "comment")))
                {
                    DateTime sd;
                    string k = m.Groups[1].Value, v = m.Groups[2].Value;
                    if (k == "soz" && mine && DateTime.TryParseExact(v, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out sd)) mySoz = sd;
                    // takvimden gelen soz: "<kullanici-id>@<tarih>"; kendi verdigi soz varsa o gecerli
                    if (k == "sozk" && !mySoz.HasValue && v.StartsWith(me + "@") && DateTime.TryParseExact(v.Substring(v.IndexOf('@') + 1), "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out sd)) mySoz = sd;
                }
            }
        }

        void LoadTasks(bool show)
        {
            Dictionary<string, object> acc = tasksAcc;
            if (acc == null) return;
            string url = Json.Str(acc, "url"), token = Json.Str(acc, "token"), user = Json.Str(acc, "user");
            long pid = panoId;
            if (show && tasksState != null) tasksState.Text = "Yükleniyor…";
            Bg(delegate
            {
                if (pid == 0)
                {
                    ApiResult pr = Api(url, "GET", "/projects?per_page=200", null, token);
                    if (pr.Status == 401) { OnUi(delegate { TasksAuthLost(); }); return; }
                    foreach (Dictionary<string, object> p in ToList(pr.Body)) if (Json.Str(p, "title") == "Pano") pid = Lng(p, "id");
                    if (pid == 0) { OnUi(delegate { if (tasksState != null) tasksState.Text = "Pano bulunamadı (hesabınız AGFO ekibinde değil)"; }); return; }
                }
                string flt = "project = " + pid + " && done = false && assignees in " + user;
                ApiResult my = Api(url, "GET", "/tasks?per_page=200&filter=" + Uri.EscapeDataString(flt), null, token);
                if (my.Status == 401) { OnUi(delegate { TasksAuthLost(); }); return; }
                List<Dictionary<string, object>> list = my.Status == 200 ? ToList(my.Body) : null;
                Dictionary<long, List<Dictionary<string, object>>> cm = new Dictionary<long, List<Dictionary<string, object>>>();
                if (list != null)
                    foreach (Dictionary<string, object> t in list)
                    {
                        ApiResult c = Api(url, "GET", "/tasks/" + Lng(t, "id") + "/comments", null, token);
                        if (c.Status == 200) cm[Lng(t, "id")] = ToList(c.Body);
                    }
                OnUi(delegate
                {
                    panoId = pid;
                    if (list == null) { if (tasksState != null) tasksState.Text = ApiMessage(my); return; }
                    tasksComments = cm;
                    NotifyNewTasks(list);
                    tasksItems = list;
                    tasksItems.Sort(delegate (Dictionary<string, object> a, Dictionary<string, object> b)
                    {
                        DateTime? da = ParseDate(Json.Str(a, "due_date")), db = ParseDate(Json.Str(b, "due_date"));
                        if (da.HasValue != db.HasValue) return da.HasValue ? -1 : 1;
                        if (da.HasValue && da.Value != db.Value) return da.Value.CompareTo(db.Value);
                        return Lng(b, "id").CompareTo(Lng(a, "id"));
                    });
                    RenderTasks();
                });
            });
        }

        void TasksAuthLost()
        {
            Updater.Log("pano anahtari gecersiz, baglanti kaldirildi");
            DisconnectTasks();
            if (tasksErr != null) tasksErr.Text = "Bağlantı geçersiz; yeniden bağlanın";
        }

        void NotifyNewTasks(List<Dictionary<string, object>> mine)
        {
            List<Dictionary<string, object>> fresh = new List<Dictionary<string, object>>();
            foreach (Dictionary<string, object> t in mine) { long id = Lng(t, "id"); if (!tasksSeen.Contains(id)) { tasksSeen.Add(id); fresh.Add(t); } }
            try { List<string> ls = new List<string>(); foreach (long v in tasksSeen) ls.Add(v.ToString()); File.WriteAllLines(TasksSeenFile, ls.ToArray()); } catch { }
            if (!tasksSeeded) { tasksSeeded = true; return; }   // ilk yukleme: var olanlar icin bildirim yok
            if (fresh.Count == 0) return;
            string text = fresh.Count == 1 ? Json.Str(fresh[0], "title") : fresh.Count + " konu";
            try
            {
                tasksOpenOnBalloon = true;
                tray.ShowBalloonTip(8000, "Göreve çağrıldınız", text, System.Windows.Forms.ToolTipIcon.Info);
            }
            catch { }
        }

        void PostTopic(string title, string detail)
        {
            Dictionary<string, object> acc = tasksAcc;
            if (acc == null || panoId == 0 || title.Trim().Length == 0) return;
            long pid = panoId;
            Bg(delegate
            {
                ApiResult r = Api(Json.Str(acc, "url"), "PUT", "/projects/" + pid + "/tasks", Json.Make("title", title.Trim(), "description", Html(detail.Trim())), Json.Str(acc, "token"));
                OnUi(delegate
                {
                    if (r.Status == 200 || r.Status == 201) SetStatus("Panoya asıldı", true);
                    else SetStatus("Asılamadı: " + ApiMessage(r), false);
                });
            });
        }

        void OpenPano(long taskId)
        {
            string url = (tasksAcc != null ? Json.Str(tasksAcc, "url") : tasksUrl) + "/pano/" + (taskId > 0 ? "#k" + taskId : "");
            if (OpenPanoInside(url)) return;
            try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(url) { UseShellExecute = true }); } catch { }
        }

        // ---------------- oturumdan konuya ----------------
        void SnapshotToPano()
        {
            if (tasksUrl == null) { SetStatus("Pano bu sunucuda açık değil", false); return; }
            if (tasksAcc == null || panoId == 0) { SetStatus("Önce Pano sayfasından hesabınızı bağlayın", false); return; }
            byte[] png = viewerForm != null ? viewerForm.SnapshotPng() : null;
            if (png == null) { SetStatus("Ekran görüntüsü alınamadı", false); return; }
            string peerName = navs["session"].Label;
            Dictionary<string, object> acc = tasksAcc;
            long pid = panoId;
            List<Dictionary<string, object>> open = new List<Dictionary<string, object>>(tasksItems);

            Window w = new Window();
            w.Title = "Panoya ekle"; w.Owner = this; w.WindowStartupLocation = WindowStartupLocation.CenterOwner;
            w.SizeToContent = SizeToContent.WidthAndHeight; w.ResizeMode = ResizeMode.NoResize; w.Background = Brushes.White;
            StackPanel s = new StackPanel(); s.Margin = new Thickness(20); s.Width = 420;
            System.Windows.Controls.Image prev = new System.Windows.Controls.Image(); prev.MaxHeight = 200; prev.Margin = new Thickness(0, 0, 0, 12);
            try
            {
                System.Windows.Media.Imaging.BitmapImage bi = new System.Windows.Media.Imaging.BitmapImage();
                bi.BeginInit(); bi.StreamSource = new MemoryStream(png); bi.CacheOption = System.Windows.Media.Imaging.BitmapCacheOption.OnLoad; bi.EndInit();
                prev.Source = bi;
            }
            catch { }
            s.Children.Add(prev);
            s.Children.Add(T.Caps("Konu", T.Dim));
            ComboBox cb = new ComboBox(); cb.Margin = new Thickness(0, 4, 0, 10); cb.FontSize = 14;
            ComboBoxItem nw = new ComboBoxItem(); nw.Content = "Yeni konu"; nw.Tag = 0L; cb.Items.Add(nw);
            foreach (Dictionary<string, object> t in open) { ComboBoxItem ci = new ComboBoxItem(); ci.Content = Json.Str(t, "title"); ci.Tag = Lng(t, "id"); cb.Items.Add(ci); }
            cb.SelectedIndex = 0;
            s.Children.Add(cb);
            Field tf = new Field("Konu başlığı"); tf.Margin = new Thickness(0, 0, 0, 10);
            tf.Box.Text = string.IsNullOrEmpty(peerName) ? "" : peerName + " ekranı";
            s.Children.Add(tf);
            cb.SelectionChanged += delegate { tf.Visibility = ((long)((ComboBoxItem)cb.SelectedItem).Tag) == 0 ? Visibility.Visible : Visibility.Collapsed; };
            s.Children.Add(T.Caps("Not", T.Dim));
            Field nf = new Field("Kısa not"); nf.Margin = new Thickness(0, 4, 0, 14);
            s.Children.Add(nf);
            StackPanel bt = new StackPanel(); bt.Orientation = Orientation.Horizontal; bt.HorizontalAlignment = HorizontalAlignment.Right;
            Pill cancel = new Pill("Vazgeç", "", "outline"); cancel.Margin = new Thickness(0, 0, 8, 0); cancel.Click += delegate { w.Close(); };
            Pill send = new Pill("Gönder", "", "hot");
            bt.Children.Add(cancel); bt.Children.Add(send);
            s.Children.Add(bt);
            w.Content = s;
            send.Click += delegate
            {
                long tid = (long)((ComboBoxItem)cb.SelectedItem).Tag;
                string title = tf.Box.Text.Trim(), note = nf.Box.Text.Trim();
                if (tid == 0 && title.Length == 0) { tf.Box.Focus(); return; }
                bool isNew = tid == 0;
                w.Close();
                SetStatus("Panoya gönderiliyor…", true);
                Bg(delegate
                {
                    string url = Json.Str(acc, "url"), token = Json.Str(acc, "token");
                    string err = null;
                    if (isNew)
                    {
                        ApiResult c = Api(url, "PUT", "/projects/" + pid + "/tasks", Json.Make("title", title, "description", Html(note)), token);
                        if (c.Status == 200 || c.Status == 201) tid = Lng(Json.Parse(c.Body), "id"); else err = ApiMessage(c);
                    }
                    long aid = 0;
                    if (err == null)
                    {
                        string fn = "ekran-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".png";
                        ApiResult u = Upload(url, "/tasks/" + tid + "/attachments", fn, png, token);
                        if (u.Status == 200 || u.Status == 201)
                        {
                            Dictionary<string, object> ur = Json.ParseAny(u.Body) as Dictionary<string, object>;
                            object so; object[] ok = ur != null && ur.TryGetValue("success", out so) ? so as object[] : null;
                            if (ok != null && ok.Length > 0) aid = Lng(ok[0] as Dictionary<string, object>, "id");
                        }
                        else err = ApiMessage(u);
                    }
                    if (err == null)
                    {
                        string caption = !isNew && note.Length > 0 ? note : (string.IsNullOrEmpty(peerName) ? "Ekran görüntüsü" : peerName + " ekranından");
                        Api(url, "PUT", "/tasks/" + tid + "/comments", Json.Make("comment", Html(caption) + (aid > 0 ? "<!--agfo:ek=" + aid + "-->" : "")), token);
                    }
                    OnUi(delegate
                    {
                        if (err == null) { SetStatus("Panoya eklendi", true); LoadTasks(false); }
                        else SetStatus("Panoya eklenemedi: " + err, false);
                    });
                });
            };
            w.ShowDialog();
        }

        // ---------------- arayuz ----------------
        FrameworkElement BuildTasks()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);
            Border hero = new Border(); hero.Background = T.Purple; hero.CornerRadius = new CornerRadius(14); hero.Padding = new Thickness(26, 22, 26, 22);
            hero.Effect = T.Shadow(); hero.Margin = new Thickness(0, 0, 0, 22);
            DockPanel hd = new DockPanel();
            Pill web = new Pill("Panoyu aç", "", "hot"); web.Padding = new Thickness(18, 9, 18, 10); web.VerticalAlignment = VerticalAlignment.Center;
            web.Click += delegate { OpenPano(0); };
            hd.Children.Add(web); DockPanel.SetDock(web, Dock.Right);
            Pill rf = new Pill("Yenile", "", "side"); rf.Margin = new Thickness(0, 0, 8, 0); rf.VerticalAlignment = VerticalAlignment.Center;
            rf.Click += delegate { LoadTasks(true); };
            hd.Children.Add(rf); DockPanel.SetDock(rf, Dock.Right);
            StackPanel ht = new StackPanel();
            ht.Children.Add(T.Tx("Pano", 26, Brushes.White, true));
            tasksState = T.Tx("", 14, T.BA(215, 0xffffff), false);
            ht.Children.Add(tasksState);
            hd.Children.Add(ht);
            hero.Child = hd;
            s.Children.Add(hero);
            tasksBody = new StackPanel();
            s.Children.Add(tasksBody);
            return WrapTasks(Scroll(s));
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

            // panoya as
            StackPanel nw = new StackPanel();
            DockPanel row = new DockPanel();
            Pill add = new Pill("As", "", "blue"); add.Margin = new Thickness(8, 0, 0, 0); add.VerticalAlignment = VerticalAlignment.Top;
            row.Children.Add(add); DockPanel.SetDock(add, Dock.Right);
            StackPanel fields = new StackPanel();
            Field tf = new Field("Konu başlığı");
            Field df = new Field("Ayrıntı (isteğe bağlı)"); df.Margin = new Thickness(0, 8, 0, 0);
            fields.Children.Add(tf); fields.Children.Add(df);
            row.Children.Add(fields);
            Action doAdd = delegate
            {
                if (tf.Box.Text.Trim().Length == 0) return;
                PostTopic(tf.Box.Text, df.Box.Text);
                tf.Box.Text = ""; df.Box.Text = "";
            };
            add.Click += delegate { doAdd(); };
            tf.Box.KeyDown += delegate (object o, KeyEventArgs e) { if (e.Key == Key.Enter) doAdd(); };
            nw.Children.Add(row);
            Border nb = T.Section("", "Panoya as", T.Violet, nw, null); nb.Margin = new Thickness(0, 0, 0, 22);
            tasksBody.Children.Add(nb);

            tasksList = new StackPanel(); tasksList.Margin = new Thickness(-12, 0, -12, 0);
            Border lb = T.Section("", "Size çağrılan konular", T.Accent, tasksList, null); lb.Margin = new Thickness(0, 0, 0, 22);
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
            string who = Json.Str(tasksAcc, "name").Length > 0 ? Json.Str(tasksAcc, "name") : Json.Str(tasksAcc, "user");
            tasksState.Text = who + " · " + tasksItems.Count + " konu";
            DateTime today = DateTime.Today;
            CultureInfo tr = new CultureInfo("tr-TR");
            foreach (Dictionary<string, object> t in tasksItems)
            {
                Dictionary<string, object> tt = t;
                DateTime? soz, last;
                Analyze(t, out soz, out last);
                int pct = (int)Math.Round(Dbl(t, "percent_done") * 100);
                double idle = last.HasValue ? (DateTime.Now - last.Value).TotalDays : 0;
                DockPanel d = new DockPanel();
                // nabiz cubugu
                Border bar = new Border(); bar.Width = 6; bar.Height = 38; bar.CornerRadius = new CornerRadius(3); bar.Background = T.BA(40, 0x6e7496); bar.Margin = new Thickness(0, 0, 12, 0);
                Border fill = new Border(); fill.Background = T.Hot; fill.CornerRadius = new CornerRadius(3); fill.VerticalAlignment = VerticalAlignment.Bottom;
                fill.Height = Math.Max(2, 38 * pct / 100.0);
                Grid bg = new Grid(); bg.Children.Add(fill); bar.Child = bg;
                d.Children.Add(bar); DockPanel.SetDock(bar, Dock.Left);
                string chipText; Brush chipFg; uint chipBg;
                if (!soz.HasValue) { chipText = "söz verin"; chipFg = T.Hot; chipBg = 0xff3d7fu; }
                else if (soz.Value.Date < today) { chipText = "söz geçti · " + soz.Value.ToString("d MMM", tr); chipFg = T.Hot; chipBg = 0xe24b4au; }
                else { chipText = "söz · " + soz.Value.ToString("d MMM", tr); chipFg = T.Violet; chipBg = 0x7a3cf0u; }
                Border chip = T.Badge(chipText, chipFg, T.BA(22, chipBg)); chip.VerticalAlignment = VerticalAlignment.Center; chip.Margin = new Thickness(8, 0, 0, 0);
                d.Children.Add(chip); DockPanel.SetDock(chip, Dock.Right);
                StackPanel tx = new StackPanel(); tx.VerticalAlignment = VerticalAlignment.Center;
                TextBlock ttl = T.Tx(Json.Str(t, "title"), 14.5, T.Ink, true); ttl.TextTrimming = TextTrimming.CharacterEllipsis;
                tx.Children.Add(ttl);
                string sub = "%" + pct + (idle >= 3 ? " · " + (int)idle + " gündür nabız yok" : last.HasValue ? " · son hareket " + last.Value.ToString("d MMM HH:mm", tr) : "");
                tx.Children.Add(T.Tx(sub, 12.5, idle >= 3 ? (Brush)T.Hot : T.Dim, false));
                d.Children.Add(tx);
                Row r = new Row(d);
                if (idle >= 6) r.Opacity = 0.6;
                r.MouseLeftButtonUp += delegate (object o, MouseButtonEventArgs e) { OpenPano(Lng(tt, "id")); };
                r.ToolTip = "Panoda aç (nabız ver, söz ver)";
                tasksList.Children.Add(r);
            }
            if (tasksItems.Count == 0) { TextBlock e = T.Tx("Size çağrılan açık konu yok", 14, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4); tasksList.Children.Add(e); }
        }
    }
}
