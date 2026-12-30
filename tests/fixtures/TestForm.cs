// The local test window of the desktop tests. Usage: TestForm.exe <form|google|timetable> <result file>
using System; using System.Drawing; using System.IO; using System.Windows.Forms;
class Quiet : Form { protected override bool ShowWithoutActivation { get { return true; } } }
static class P {
    [STAThread] static void Main(string[] a) {
        Application.EnableVisualStyles();
        var f = new Quiet { StartPosition = FormStartPosition.Manual, Location = new Point(60, 60), Size = new Size(520, 420), Font = new Font("Segoe UI", 10f) };
        Action<string> log = s => File.AppendAllText(a[1], s + "\n");
        if (a[0] == "google") { f.Text = "Sign in - Google Accounts"; Add(f, new Button { Text = "Next", Name = "next" }, 20, 60, b => ((Button)b).Click += (s, e) => log("google next")); Add(f, new TextBox { AccessibleName = "Email" }, 20, 20, null); }
        else if (a[0] == "timetable") {
            f.Text = "School timetable 3.B"; var g = new DataGridView { Dock = DockStyle.Fill, ReadOnly = true, AllowUserToAddRows = false, RowHeadersVisible = false };
            foreach (var c in new[] { "Day", "Lesson 1", "Lesson 2", "Lesson 3" }) g.Columns.Add(c, c);
            g.Rows.Add("Monday", "Maths", "Czech", "Physics"); g.Rows.Add("Tuesday", "English", "Databases", "PE"); g.Rows.Add("Wednesday", "Networks", "Maths", "History"); f.Controls.Add(g);
            g.CellValueChanged += (s, e) => log("changed"); }
        else {
            f.Text = "Order form - Test";
            Add(f, new Label { Text = "Pickup code: 8Q-217", AutoSize = true }, 20, 20, null);
            var name = new TextBox { AccessibleName = "Your name", Width = 260 }; Add(f, name, 20, 60, null);
            var note = new TextBox { AccessibleName = "Note", Width = 260 }; Add(f, note, 20, 100, null);
            Add(f, new TextBox { AccessibleName = "Password", UseSystemPasswordChar = true, Width = 260 }, 20, 140, null);
            Add(f, new TextBox { AccessibleName = "Diary", Multiline = true, Width = 260, Height = 70, Text = "Monday: my own words.\r\nTuesday: more of them." }, 20, 240, null);
            Add(f, new Button { Text = "Cancel order", Width = 130 }, 20, 190, b => ((Button)b).Click += (s, e) => log("cancel"));
            Add(f, new Button { Text = "Save draft", Width = 130 }, 160, 190, b => ((Button)b).Click += (s, e) => log("save|" + name.Text + "|" + note.Text));
            Add(f, new Button { Text = "Send order", Width = 130 }, 300, 190, b => ((Button)b).Click += (s, e) => log("send"));
        }
        Application.Run(f);
    }
    static void Add(Form f, Control c, int x, int y, Action<Control> with) { c.Location = new Point(x, y); if (with != null) with(c); f.Controls.Add(c); }
}
