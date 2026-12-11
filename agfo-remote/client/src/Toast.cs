// AGFO Remote istemcisi - sag alt kosede mesaj bildirimi: gonderen, mesaj, yanit kutusu, Ac
// Odak calmaz; uzerine gelince ya da yazarken kapanmaz; ~15 sn sonra kendiliginden kapanir.
using System;
using System.Drawing;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class ToastForm : Form
    {
        readonly Label title, body;
        readonly TextBox reply;
        readonly Button send, open;
        readonly Panel replyRow;
        readonly Timer timer;
        int left;
        string peer;

        public event Action<string, string> Reply;   // karsi kimlik, metin
        public event Action<string> OpenChat;         // karsi kimlik

        public ToastForm()
        {
            FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true;
            StartPosition = FormStartPosition.Manual; BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Size = new Size(360, 170); Padding = new Padding(1);

            Panel frame = new Panel(); frame.Dock = DockStyle.Fill; frame.BackColor = Color.White;
            Panel head = new Panel(); head.Dock = DockStyle.Top; head.Height = 34; head.BackColor = Ui.Head;
            title = new Label(); title.ForeColor = Color.White; title.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            title.AutoSize = false; title.TextAlign = ContentAlignment.MiddleLeft; title.Dock = DockStyle.Fill; title.Padding = new Padding(10, 0, 0, 0);
            Label close = new Label(); close.Text = "×"; close.ForeColor = Color.White; close.Font = new Font("Segoe UI", 13f);
            close.Dock = DockStyle.Right; close.Width = 34; close.TextAlign = ContentAlignment.MiddleCenter; close.Cursor = Cursors.Hand;
            close.Click += delegate { Hide(); };
            head.Controls.Add(title); head.Controls.Add(close);

            body = new Label(); body.Dock = DockStyle.Fill; body.Padding = new Padding(12, 8, 12, 4); body.ForeColor = Ui.Ink;
            body.AutoEllipsis = true; body.Cursor = Cursors.Hand;
            body.Click += delegate { if (OpenChat != null && peer != null) OpenChat(peer); Hide(); };

            replyRow = new Panel(); replyRow.Dock = DockStyle.Bottom; replyRow.Height = 44; replyRow.Padding = new Padding(10, 7, 10, 7); replyRow.BackColor = Ui.Side;
            open = Ui.Btn("Aç", Ui.Violet, 54); open.Dock = DockStyle.Right; open.Margin = new Padding(0);
            open.Click += delegate { if (OpenChat != null && peer != null) OpenChat(peer); Hide(); };
            send = Ui.Btn("Gönder", Ui.Orange, 74); send.Dock = DockStyle.Right;
            send.Click += delegate { DoReply(); };
            reply = new TextBox(); reply.Dock = DockStyle.Fill; reply.Font = new Font("Segoe UI", 10.5f);
            reply.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; DoReply(); } else if (e.KeyCode == Keys.Escape) Hide(); };
            Panel pad = new Panel(); pad.Dock = DockStyle.Fill; pad.Padding = new Padding(0, 1, 6, 0); pad.Controls.Add(reply);
            Panel gap = new Panel(); gap.Dock = DockStyle.Right; gap.Width = 6; gap.BackColor = Ui.Side;
            replyRow.Controls.Add(pad); replyRow.Controls.Add(send); replyRow.Controls.Add(gap); replyRow.Controls.Add(open);

            frame.Controls.Add(body); frame.Controls.Add(replyRow); frame.Controls.Add(head);
            Controls.Add(frame);
            BackColor = Ui.Head; // ince cerceve

            timer = new Timer(); timer.Interval = 1000;
            timer.Tick += delegate
            {
                if (ContainsFocus || ClientRectangle.Contains(PointToClient(Cursor.Position)) || reply.TextLength > 0) return;
                if (--left <= 0) Hide();
            };
        }

        protected override bool ShowWithoutActivation { get { return true; } }
        protected override CreateParams CreateParams
        {
            get { CreateParams cp = base.CreateParams; cp.ExStyle |= 0x00000080 | 0x00000008; return cp; } // TOOLWINDOW | TOPMOST
        }

        void DoReply()
        {
            string t = reply.Text.Trim();
            if (t.Length == 0 || peer == null) return;
            if (Reply != null) Reply(peer, t);
            reply.Clear();
            body.Text = "Siz: " + t;
            left = 4;
        }

        // canReply: yanit kutusu gorunsun mu (dosya bildirimlerinde hayir)
        public void ShowMessage(string peerId, string from, string text, bool canReply)
        {
            bool samePeer = Visible && peer == peerId;
            peer = peerId;
            title.Text = from;
            body.Text = samePeer && body.Text.Length > 0 && body.Text.Length < 400 ? body.Text + "\n" + text : text;
            replyRow.Visible = true;
            reply.Visible = send.Visible = canReply;
            Rectangle wa = Screen.PrimaryScreen.WorkingArea;
            Location = new Point(wa.Right - Width - 12, wa.Bottom - Height - 12);
            left = 15;
            if (!Visible) Show();
            TopMost = true;
            timer.Start();
        }

        protected override void OnVisibleChanged(EventArgs e)
        {
            base.OnVisibleChanged(e);
            if (!Visible) { timer.Stop(); body.Text = ""; }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Hide(); return; }
            base.OnFormClosing(e);
        }
    }
}
