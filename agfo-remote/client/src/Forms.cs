// AGFO Remote istemcisi - mesaj penceresi, uzak dosyalar penceresi, uzak komut satiri penceresi
using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal static class Ui
    {
        public static readonly Color Ink = Color.FromArgb(31, 37, 71);
        public static readonly Color Violet = Color.FromArgb(90, 69, 240);
        public static readonly Color Orange = Color.FromArgb(255, 95, 61);
        public static readonly Color Dim = Color.FromArgb(120, 126, 160);
        public static readonly Color Head = Color.FromArgb(43, 26, 107);
        public static readonly Color Foot = Color.FromArgb(243, 244, 252);

        public static Button Btn(string text, Color back, int w)
        {
            Button b = new Button();
            b.Text = text; b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0;
            b.BackColor = back; b.ForeColor = Color.White; b.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            b.Size = new Size(w, 30); b.Margin = new Padding(4, 0, 0, 0);
            return b;
        }

        public static Panel Header(string text, out Label label)
        {
            Panel p = new Panel(); p.Dock = DockStyle.Top; p.Height = 44; p.BackColor = Head;
            label = new Label(); label.Text = text; label.ForeColor = Color.White; label.AutoSize = true;
            label.Font = new Font("Segoe UI", 11f, FontStyle.Bold); label.Location = new Point(12, 11);
            p.Controls.Add(label);
            return p;
        }

        public static object[] Arr(Dictionary<string, object> m, string k)
        {
            object v; if (m == null || !m.TryGetValue(k, out v) || v == null) return new object[0];
            if (v is object[]) return (object[])v;
            if (v is ArrayList) return ((ArrayList)v).ToArray();
            return new object[0];
        }
    }

    // ---------------- Mesaj (izinsiz) ----------------
    internal class ChatForm : Form
    {
        readonly Hub hub;
        public readonly string PeerId;
        readonly string peerName;
        readonly TextBox log, input;
        public event Action<string> SendFileRequested;

        public ChatForm(Hub h, string peerId, string name)
        {
            hub = h; PeerId = peerId; peerName = name;
            Text = name + " · AGFO Remote"; Size = new Size(440, 520); MinimumSize = new Size(340, 320);
            StartPosition = FormStartPosition.CenterScreen; BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;
            Label hl; Panel head = Ui.Header(name, out hl);

            log = new TextBox(); log.Multiline = true; log.ReadOnly = true; log.ScrollBars = ScrollBars.Vertical;
            log.Dock = DockStyle.Fill; log.BorderStyle = BorderStyle.None; log.BackColor = Color.White; log.Font = new Font("Segoe UI", 10f);

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 84; foot.BackColor = Ui.Foot; foot.Padding = new Padding(10);
            input = new TextBox(); input.Dock = DockStyle.Top; input.Font = new Font("Segoe UI", 10.5f);
            input.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; Send(); } };
            FlowLayoutPanel bar = new FlowLayoutPanel(); bar.Dock = DockStyle.Bottom; bar.Height = 34; bar.FlowDirection = FlowDirection.RightToLeft;
            Button send = Ui.Btn("Gönder", Ui.Orange, 96); send.Click += delegate { Send(); };
            Button file = Ui.Btn("Dosya gönder", Ui.Violet, 120);
            file.Click += delegate { if (SendFileRequested != null) SendFileRequested(PeerId); };
            bar.Controls.Add(send); bar.Controls.Add(file);
            foot.Controls.Add(bar); foot.Controls.Add(input);

            Controls.Add(log); Controls.Add(foot); Controls.Add(head);
            Shown += delegate { input.Focus(); };
        }

        void Send()
        {
            string t = input.Text.Trim();
            if (t.Length == 0) return;
            hub.SendJson(Json.Make("t", "msg", "to", PeerId, "text", t));
            Line("Siz", t);
            input.Clear();
        }

        public void Line(string who, string text)
        {
            log.AppendText((log.TextLength > 0 ? "\r\n" : "") + DateTime.Now.ToString("HH:mm") + "  " + who + ": " + text.Replace("\n", "\r\n    "));
        }

        public void Note(string text)
        {
            log.AppendText((log.TextLength > 0 ? "\r\n" : "") + DateTime.Now.ToString("HH:mm") + "  · " + text);
        }

        public void Incoming(string text) { Line(peerName, text); }
    }

    // ---------------- Uzak dosyalar (izinli oturum) ----------------
    internal class FilesForm : Form, ISessionView
    {
        readonly Hub hub;
        readonly TextBox pathBox;
        readonly ListView list;
        readonly Label status;
        readonly Transfers tx;
        readonly Dictionary<string, string> saveAs = new Dictionary<string, string>();
        string current = "";
        bool closedByServer;

        public FilesForm(Hub h, string peer)
        {
            hub = h;
            Text = peer + " · Dosyalar · AGFO Remote"; Size = new Size(760, 560); MinimumSize = new Size(520, 360);
            StartPosition = FormStartPosition.CenterScreen; BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;
            Label hl; Panel head = Ui.Header(peer + " · Dosyalar", out hl);

            Panel nav = new Panel(); nav.Dock = DockStyle.Top; nav.Height = 44; nav.Padding = new Padding(10, 7, 10, 7); nav.BackColor = Ui.Foot;
            Button up = Ui.Btn("Yukarı", Ui.Violet, 80); up.Dock = DockStyle.Left; up.Click += delegate { Up(); };
            Button go = Ui.Btn("Git", Ui.Violet, 60); go.Dock = DockStyle.Right; go.Click += delegate { Open(pathBox.Text.Trim()); };
            pathBox = new TextBox(); pathBox.Dock = DockStyle.Fill; pathBox.Font = new Font("Segoe UI", 10.5f);
            pathBox.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; Open(pathBox.Text.Trim()); } };
            Panel pad = new Panel(); pad.Dock = DockStyle.Fill; pad.Padding = new Padding(8, 2, 8, 0); pad.Controls.Add(pathBox);
            nav.Controls.Add(pad); nav.Controls.Add(go); nav.Controls.Add(up);

            list = new ListView(); list.View = View.Details; list.FullRowSelect = true; list.Dock = DockStyle.Fill;
            list.BorderStyle = BorderStyle.None; list.HideSelection = false;
            list.Columns.Add("Ad", 380); list.Columns.Add("Boyut", 100); list.Columns.Add("Değişiklik", 150);
            list.DoubleClick += delegate { OpenSelected(); };

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 50; foot.BackColor = Ui.Foot; foot.Padding = new Padding(10);
            FlowLayoutPanel bar = new FlowLayoutPanel(); bar.Dock = DockStyle.Right; bar.Width = 470; bar.FlowDirection = FlowDirection.RightToLeft;
            Button end = Ui.Btn("Bitir", Ui.Orange, 80); end.Click += delegate { Close(); };
            Button get = Ui.Btn("İndir", Ui.Violet, 80); get.Click += delegate { Download(); };
            Button put = Ui.Btn("Yükle", Ui.Violet, 80); put.Click += delegate { Upload(); };
            Button mk = Ui.Btn("Yeni klasör", Ui.Violet, 110); mk.Click += delegate { NewFolder(); };
            Button re = Ui.Btn("Yenile", Ui.Violet, 80); re.Click += delegate { Open(current); };
            bar.Controls.Add(end); bar.Controls.Add(get); bar.Controls.Add(put); bar.Controls.Add(mk); bar.Controls.Add(re);
            status = new Label(); status.Dock = DockStyle.Fill; status.ForeColor = Ui.Dim; status.TextAlign = ContentAlignment.MiddleLeft;
            foot.Controls.Add(status); foot.Controls.Add(bar);

            Controls.Add(list); Controls.Add(foot); Controls.Add(nav); Controls.Add(head);

            tx = new Transfers(delegate (Dictionary<string, object> m) { m["t"] = "op"; return hub.SendJson(m); },
                delegate (Dictionary<string, object> m) { string p; return saveAs.TryGetValue(Json.Str(m, "fid"), out p) ? p : null; });
            tx.Progress += delegate (string fid, string name, bool inc, long done, long total)
            {
                status.Text = (inc ? "İndiriliyor: " : "Yükleniyor: ") + name + "  " + Transfers.Size(done) + " / " + Transfers.Size(total);
            };
            tx.Finished += delegate (string fid, string name, bool inc, string path, string err)
            {
                saveAs.Remove(fid);
                if (err != null) { status.Text = name + ": " + err; status.ForeColor = Ui.Orange; return; }
                status.ForeColor = Ui.Dim;
                status.Text = inc ? "İndirildi: " + path : "Yüklendi: " + name;
                if (!inc) Open(current);
            };
            Shown += delegate { Open(""); };
        }

        void Open(string p) { status.ForeColor = Ui.Dim; status.Text = "Açılıyor…"; hub.SendJson(Json.Make("t", "op", "o", "ls", "path", p)); }

        void Up()
        {
            if (current.Length == 0) return;
            string t = current.TrimEnd('\\', '/'), parent = null;
            if (t.Length > 0 && !t.EndsWith(":")) { try { parent = Path.GetDirectoryName(t); } catch { } }
            Open(parent ?? "");
        }

        void OpenSelected()
        {
            if (list.SelectedItems.Count == 0) return;
            Dictionary<string, object> it = (Dictionary<string, object>)list.SelectedItems[0].Tag;
            if (Json.Bool(it, "d")) Open(Json.Str(it, "p")); else Download();
        }

        void Download()
        {
            if (list.SelectedItems.Count == 0) return;
            Dictionary<string, object> it = (Dictionary<string, object>)list.SelectedItems[0].Tag;
            if (Json.Bool(it, "d")) { status.Text = "Klasör indirilemez; bir dosya seçin"; return; }
            using (SaveFileDialog d = new SaveFileDialog())
            {
                d.FileName = Json.Str(it, "n");
                d.InitialDirectory = Transfers.DownloadDir();
                try { Directory.CreateDirectory(d.InitialDirectory); } catch { }
                if (d.ShowDialog(this) != DialogResult.OK) return;
                string fid = Guid.NewGuid().ToString("N");
                saveAs[fid] = d.FileName;
                if (File.Exists(d.FileName)) { try { File.Delete(d.FileName); } catch { } }
                hub.SendJson(Json.Make("t", "op", "o", "get", "path", Json.Str(it, "p"), "fid", fid));
                status.Text = "İndirme başlıyor…";
            }
        }

        void Upload()
        {
            if (current.Length == 0) { status.Text = "Önce bir klasör açın"; return; }
            using (OpenFileDialog d = new OpenFileDialog())
            {
                d.Multiselect = true;
                if (d.ShowDialog(this) != DialogResult.OK) return;
                foreach (string f in d.FileNames)
                {
                    try { tx.SendFile(f, null, Json.Make("dir", current)); }
                    catch (Exception ex) { status.Text = Path.GetFileName(f) + ": " + ex.Message; }
                }
            }
        }

        void NewFolder()
        {
            if (current.Length == 0) { status.Text = "Önce bir klasör açın"; return; }
            using (NameForm nf = new NameForm("Yeni klasör", "Klasör adı"))
            {
                nf.Text = "Yeni klasör";
                if (nf.ShowDialog(this) != DialogResult.OK) return;
                hub.SendJson(Json.Make("t", "op", "o", "mkdir", "path", Path.Combine(current, Transfers.SafeName(nf.Value))));
            }
        }

        public void OnReply(Dictionary<string, object> m)
        {
            if (tx.Handle(m)) return;
            string o = Json.Str(m, "o");
            if (o == "err") { status.Text = Json.Str(m, "msg"); status.ForeColor = Ui.Orange; return; }
            if (o != "ls") return;
            current = Json.Str(m, "path"); pathBox.Text = current;
            list.BeginUpdate(); list.Items.Clear();
            int n = 0;
            foreach (object x in Ui.Arr(m, "items"))
            {
                Dictionary<string, object> it = x as Dictionary<string, object>; if (it == null) continue;
                bool dir = Json.Bool(it, "d");
                ListViewItem li = new ListViewItem(Json.Str(it, "n"));
                long size = 0; long.TryParse(Json.Str(it, "s"), out size);
                li.SubItems.Add(dir ? "" : Transfers.Size(size)); li.SubItems.Add(Json.Str(it, "m"));
                li.Tag = it; if (dir) li.ForeColor = Ui.Violet;
                list.Items.Add(li); n++;
            }
            list.EndUpdate();
            status.ForeColor = Ui.Dim; status.Text = n + " öğe";
        }

        public void OnFrame(byte[] data) { }

        public void CloseByServer(string reason) { closedByServer = true; tx.CancelAll(); Close(); }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            if (!closedByServer) { tx.CancelAll(); hub.SendJson(Json.Make("t", "end")); }
            base.OnFormClosed(e);
        }
    }

    // ---------------- Uzak komut satiri (izinli oturum) ----------------
    internal class ShellForm : Form, ISessionView
    {
        readonly Hub hub;
        readonly TextBox log, input;
        readonly Label prompt;
        readonly List<string> history = new List<string>();
        int hpos;
        bool closedByServer;

        public ShellForm(Hub h, string peer)
        {
            hub = h;
            Text = peer + " · Komut satırı · AGFO Remote"; Size = new Size(820, 540); MinimumSize = new Size(520, 320);
            StartPosition = FormStartPosition.CenterScreen; BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;
            Label hl; Panel head = Ui.Header(peer + " · Komut satırı (PowerShell)", out hl);
            Button end = Ui.Btn("Bitir", Ui.Orange, 80); end.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            end.Click += delegate { Close(); };
            head.Controls.Add(end);
            head.Resize += delegate { end.Location = new Point(head.Width - end.Width - 10, 7); };

            log = new TextBox(); log.Multiline = true; log.ReadOnly = true; log.ScrollBars = ScrollBars.Both; log.WordWrap = false;
            log.Dock = DockStyle.Fill; log.BorderStyle = BorderStyle.None; log.BackColor = Color.White; log.ForeColor = Ui.Ink;
            log.Font = new Font("Consolas", 10f); log.MaxLength = 0;

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 40; foot.BackColor = Ui.Foot; foot.Padding = new Padding(8, 8, 8, 6);
            prompt = new Label(); prompt.Dock = DockStyle.Left; prompt.AutoSize = true; prompt.ForeColor = Ui.Violet;
            prompt.Font = new Font("Consolas", 10f, FontStyle.Bold); prompt.Text = "PS> "; prompt.Padding = new Padding(0, 3, 4, 0);
            input = new TextBox(); input.Dock = DockStyle.Fill; input.Font = new Font("Consolas", 10.5f); input.BorderStyle = BorderStyle.FixedSingle;
            input.KeyDown += OnKey;
            foot.Controls.Add(input); foot.Controls.Add(prompt);

            Controls.Add(log); Controls.Add(foot); Controls.Add(head);
            Shown += delegate { input.Focus(); };
        }

        void OnKey(object s, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Enter)
            {
                e.SuppressKeyPress = true;
                string c = input.Text;
                if (c.Trim().Length == 0) return;
                if (c.Trim() == "cls" || c.Trim() == "clear") { log.Clear(); input.Clear(); return; }
                Append(prompt.Text + c);
                hub.SendJson(Json.Make("t", "op", "o", "in", "s", c));
                history.Add(c); hpos = history.Count; input.Clear();
            }
            else if (e.KeyCode == Keys.Up && history.Count > 0) { e.SuppressKeyPress = true; hpos = Math.Max(0, hpos - 1); input.Text = history[hpos]; input.SelectionStart = input.TextLength; }
            else if (e.KeyCode == Keys.Down && history.Count > 0) { e.SuppressKeyPress = true; hpos = Math.Min(history.Count, hpos + 1); input.Text = hpos < history.Count ? history[hpos] : ""; input.SelectionStart = input.TextLength; }
        }

        void Append(string line)
        {
            if (log.TextLength > 400000) log.Text = log.Text.Substring(log.TextLength - 200000);
            log.AppendText((log.TextLength > 0 ? "\r\n" : "") + line);
        }

        public void OnReply(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o"), t = Json.Str(m, "s");
            if (o == "out") Append(t);
            else if (o == "err") Append("! " + t);
            else if (o == "cwd") prompt.Text = "PS " + t + "> ";
            else if (o == "exit") Append("· " + t);
        }

        public void OnFrame(byte[] data) { }

        public void CloseByServer(string reason) { closedByServer = true; Close(); }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            if (!closedByServer) hub.SendJson(Json.Make("t", "end"));
            base.OnFormClosed(e);
        }
    }
}
