using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class Program
{
    internal static string InstallRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "pdomain-ocr-simple-gui");
    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            if (args.Length == 1 && args[0] == "--launch") { Launch(); return; }
            Application.Run(new SetupForm(args.Length == 1 && args[0] == "--uninstall"));
        }
        catch (Exception error) { MessageBox.Show(error.Message, "OCR Simple GUI", MessageBoxButtons.OK, MessageBoxIcon.Error); }
    }
    internal static ProcessStartInfo PowerShell(string script, string arguments)
    {
        return new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), @"WindowsPowerShell\v1.0\powershell.exe"), "-STA -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\" " + arguments) {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
    }
    internal static void Launch()
    {
        string json = File.ReadAllText(Path.Combine(InstallRoot, "launch.json"));
        var launch = new JavaScriptSerializer().Deserialize<System.Collections.Generic.Dictionary<string, string>>(json);
        string executable = launch["desktop_executable"];
        if (!File.Exists(executable)) throw new IOException("The installed desktop launcher is missing. Run Setup again to repair the installation.");
        Process.Start(new ProcessStartInfo(executable) { UseShellExecute = false, CreateNoWindow = true });
    }
}

internal sealed class SetupForm : Form
{
    private readonly ListView log = new ListView { View = View.Details, FullRowSelect = true, ShowItemToolTips = true, Dock = DockStyle.Fill, AccessibleName = "Setup log" };
    private readonly Label status = new Label { Dock = DockStyle.Top, Height = 64, Padding = new Padding(10) };
    private readonly ProgressBar progress = new ProgressBar { Dock = DockStyle.Top, Height = 18 };
    private readonly Button action = new Button { Text = "Install", Width = 110 };
    private readonly Button guide = new Button { Text = "GPU setup guide", Width = 150 };
    private readonly Button close = new Button { Text = "Cancel", Width = 110 };
    private readonly Button prepareRuntime = new Button { Text = "Install Visual C++ Runtime", AutoSize = true, Visible = false };
    private readonly CheckBox removeData = new CheckBox { Text = "Also delete this app's projects, uploads, outputs, and settings", AutoSize = true, Location = new Point(12, 2) };
    private readonly CheckBox removeModels = new CheckBox { Text = "Checking downloaded OCR model files…", Enabled = false, AutoSize = true, Location = new Point(12, 26) };
    private readonly CheckBox removeSuite = new CheckBox { Text = "Remove the shared pdomain app registry and interface preferences", AutoSize = true, Location = new Point(12, 50), Visible = false };
    private readonly CheckBox removeCache = new CheckBox { Text = "Prune unused packages from the uv cache", AutoSize = true, Location = new Point(12, 74), Visible = false };
    private readonly CheckBox removeVcRuntime = new CheckBox { Text = "Remove the Microsoft Visual C++ Redistributable (x64)", Checked = false, Enabled = false, AutoSize = true, Location = new Point(12, 98) };
    private readonly CheckBox removeUv = new CheckBox { Enabled = false, AutoSize = true, Location = new Point(12, 122) };
    private readonly CheckBox removePython = new CheckBox { Enabled = false, AutoSize = true, Location = new Point(12, 146) };
    private readonly CheckBox removeUvCache = new CheckBox { Enabled = false, AutoSize = true, Location = new Point(12, 170) };
    private readonly CheckBox installUv = new CheckBox { AutoSize = true, Location = new Point(12, 2) };
    private readonly CheckBox installPython = new CheckBox { AutoSize = true, Location = new Point(12, 26) };
    private readonly CheckBox installVcRuntime = new CheckBox { AutoSize = true, Location = new Point(12, 50) };
    private readonly CheckBox installModels = new CheckBox { AutoSize = true, Location = new Point(12, 74) };
    private readonly CheckBox automaticUpdateChecks = new CheckBox { Text = "Automatically check for updates", Checked = true, AutoSize = true, Location = new Point(12, 98) };
    private readonly Dictionary<string, string> dependencyOrigins = new Dictionary<string, string>();
    private bool offerPrune;
    private bool offerRuntimeRemoval;
    private bool offerUvRemoval;
    private bool offerPythonRemoval;
    private bool offerCacheRemoval;
    private string modelCleanupToken;
    private int modelCleanupCount;
    private bool automaticUpdateChoiceKnown;
    private const string GpuGuide = "https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/usage/nvidia-gpu-setup.md";
    private readonly bool uninstall;
    private string scratch;
    private bool running;
    private bool checkingDependencies;
    private bool complete;
    private bool deleteData;
    private bool deleteModels;
    private bool deleteSuite;
    private bool deleteCache;
    private bool deleteVcRuntime;
    private readonly StringBuilder operationLog = new StringBuilder();
    private const string StepPrefix = "PD_OCR_SETUP_STEP: ";
    private string operationStep;
    private bool showStep = true;

    internal SetupForm(bool removing)
    {
        uninstall = removing;
        operationStep = uninstall ? "Uninstall" : "Setup";
        Text = uninstall ? "Remove OCR Simple GUI" : "Install OCR Simple GUI";
        using (Stream icon = typeof(SetupForm).Assembly.GetManifestResourceStream("setup.ico"))
            Icon = new Icon(icon);
        Size = new Size(760, 640); MinimumSize = new Size(600, 520); StartPosition = FormStartPosition.CenterScreen;
        status.Height = uninstall ? 144 : 110;
        status.Text = uninstall ? "Checking which files and shared components can be removed." : "Checking which OCR dependencies are installed.";
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 45, FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(5) };
        buttons.Controls.Add(close); buttons.Controls.Add(action);
        if (!uninstall) { buttons.Controls.Add(prepareRuntime); buttons.Controls.Add(guide); }
        var options = new Panel { Dock = DockStyle.Top, Height = uninstall ? 198 : 182 };
        if (uninstall)
        {
            options.Controls.AddRange(new Control[] { removeData, removeModels, removeSuite, removeCache, removeVcRuntime, removeUv, removePython, removeUvCache });
            LoadDependencyOrigins();
        }
        else
        {
            var modelExplanation = new Label {
                AutoSize = false, Location = new Point(12, 78), Size = new Size(560, 48),
                Text = "DocTR is the included OCR engine. Its models find and read text on scanned pages. " +
                    "Separate machine-learning layout files help identify page regions and their reading order. " +
                    "If you skip this step, OCR downloads any missing model files the first time you run it."
            };
            installModels.Location = new Point(12, 128);
            automaticUpdateChecks.Location = new Point(12, 154);
            options.Controls.AddRange(new Control[] { installUv, installPython, installVcRuntime, modelExplanation, installModels, automaticUpdateChecks });
            automaticUpdateChecks.Enabled = false;
            automaticUpdateChecks.CheckedChanged += delegate { automaticUpdateChoiceKnown = true; };
            ShowInstallDependencies(null);
        }
        removeData.CheckedChanged += delegate { RefreshRemovalWarning(); };
        removeModels.CheckedChanged += delegate { RefreshRemovalWarning(); };
        removeSuite.CheckedChanged += delegate { RefreshRemovalWarning(); };
        removeCache.CheckedChanged += delegate { RefreshUvChoices(); };
        removeVcRuntime.CheckedChanged += delegate { RefreshRemovalWarning(); };
        removeUv.CheckedChanged += delegate
        {
            if (removeUv.Checked) removeCache.Checked = false;
            removePython.Checked = removeUv.Checked && offerPythonRemoval;
            removeUvCache.Checked = removeUv.Checked && offerCacheRemoval;
            RefreshUvChoices();
        };
        removePython.CheckedChanged += delegate { RefreshRemovalWarning(); };
        removeUvCache.CheckedChanged += delegate { RefreshUvChoices(); };
        guide.Click += delegate { Process.Start(new ProcessStartInfo(GpuGuide) { UseShellExecute = true }); };
        prepareRuntime.Click += async delegate { await PrepareRuntime(); };
        log.Columns.Add("Step", 160);
        log.Columns.Add("Message", 560);
        log.KeyDown += CopyLogSelection;
        log.Resize += delegate
        {
            log.Columns[1].Width = Math.Max(120, log.ClientSize.Width - log.Columns[0].Width - SystemInformation.VerticalScrollBarWidth);
        };
        Controls.Add(log); Controls.Add(progress);
        Controls.Add(options);
        Controls.Add(status); Controls.Add(buttons);
        action.Text = uninstall ? "Remove" : "Install";
        action.Enabled = false;
        action.Click += delegate { if (complete) { Program.Launch(); Close(); } else BeginOperation(); };
        if (uninstall) Shown += delegate { BeginSuiteProbe(); };
        else Shown += async delegate { await ProbeInstallDependencies(); };
        close.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e)
        {
            if (checkingDependencies) { e.Cancel = true; return; }
            if (running) { e.Cancel = true; MessageBox.Show(this, "Please wait for the current operation to finish. Closing this window cannot safely cancel package installation.", Text); }
        };
        FormClosed += delegate { if (scratch != null) { try { Directory.Delete(scratch, true); } catch (IOException) { } catch (UnauthorizedAccessException) { } } };
    }
    private void Append(string line)
    {
        if (line == null) return;
        lock (operationLog)
        {
            if (line.StartsWith(StepPrefix, StringComparison.Ordinal))
            {
                string next = line.Substring(StepPrefix.Length);
                if (operationStep == next) return;
                operationStep = next;
                showStep = true;
                operationLog.AppendLine("[" + next + "]");
                return;
            }
            operationLog.AppendLine(line);
            if (String.IsNullOrWhiteSpace(line) || (!uninstall && IsUvPathHint(line)) || IsDisposed) return;
            string step = showStep ? operationStep : "";
            showStep = false;
            BeginInvoke((Action)delegate
            {
                var row = new ListViewItem(step) { ToolTipText = line };
                row.SubItems.Add(line);
                log.Items.Add(row);
                row.EnsureVisible();
            });
        }
    }
    private void CopyLogSelection(object sender, KeyEventArgs e)
    {
        if (!e.Control || e.KeyCode != Keys.C || log.SelectedItems.Count == 0) return;
        var text = new StringBuilder();
        foreach (ListViewItem row in log.SelectedItems)
        {
            if (row.Text.Length > 0) text.Append(row.Text).Append('\t');
            text.AppendLine(row.SubItems[1].Text);
        }
        try { Clipboard.SetText(text.ToString()); }
        catch (System.Runtime.InteropServices.ExternalException) { }
        e.SuppressKeyPress = true;
    }
    private static bool IsUvPathHint(string line)
    {
        string text = line.Trim();
        return (text.StartsWith("To add ", StringComparison.OrdinalIgnoreCase) &&
                text.EndsWith(" to your PATH, either restart your shell or run:", StringComparison.OrdinalIgnoreCase)) ||
            (text.StartsWith("set Path=", StringComparison.OrdinalIgnoreCase) &&
                text.EndsWith(";%Path%   (cmd)", StringComparison.OrdinalIgnoreCase)) ||
            (text.StartsWith("$env:Path = ", StringComparison.OrdinalIgnoreCase) &&
                text.EndsWith(";$env:Path\"   (powershell)", StringComparison.OrdinalIgnoreCase)) ||
            (text.StartsWith("warning: ", StringComparison.OrdinalIgnoreCase) &&
                (text.IndexOf(" is not on your PATH. To use installed tools, ", StringComparison.OrdinalIgnoreCase) >= 0 ||
                 text.IndexOf(" is not on your PATH. To use installed Python executables, ", StringComparison.OrdinalIgnoreCase) >= 0)) ||
            text.Equals("If 'pdomain-ocr-simple-gui' is not found, ensure uv's tool bin is on your PATH.", StringComparison.Ordinal) ||
            text.Equals("uv tool update-shell", StringComparison.Ordinal);
    }
    private void SaveInstallLog()
    {
        try
        {
            string cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "pdomain-ocr-simple-gui", "Cache");
            Directory.CreateDirectory(cache);
            string text;
            lock (operationLog) { text = operationLog.ToString(); }
            File.WriteAllText(Path.Combine(cache, "setup.log"), text);
        }
        catch (IOException error) { Append("Could not save the setup log. " + error.Message); }
        catch (UnauthorizedAccessException error) { Append("Could not save the setup log. " + error.Message); }
    }
    private string ScriptSummary()
    {
        string text;
        lock (operationLog) { text = operationLog.ToString(); }
        var chosen = new StringBuilder();
        bool started = false;
        foreach (string raw in text.Split(new[] { "\r\n", "\n" }, StringSplitOptions.RemoveEmptyEntries))
        {
            string line = raw.Trim();
            if (line.StartsWith("OCR Simple GUI was removed")) started = true;
            if (!started) continue;
            if (chosen.Length > 0) chosen.Append(' ');
            chosen.Append(line);
        }
        if (chosen.Length == 0) return "OCR Simple GUI was removed. See the details below for what was kept.";
        return chosen.ToString();
    }
    private void LoadDependencyOrigins()
    {
        try
        {
            var manifest = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(
                File.ReadAllText(Path.Combine(Program.InstallRoot, "install-manifest.json")));
            object origins;
            if (manifest != null && manifest.TryGetValue("dependencies", out origins))
            {
                var records = origins as Dictionary<string, object>;
                if (records != null)
                    foreach (var record in records)
                        dependencyOrigins[record.Key] = record.Value as string;
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        catch (ArgumentException) { }
        catch (InvalidOperationException) { }

        removeVcRuntime.Text += " (Checking ownership)";
        removeUv.Text = "Remove uv and select its available cleanup options";
        removePython.Text = "Remove all Python versions managed by uv";
        removeUvCache.Text = "Clear the entire uv package cache (" + OriginLabel("uv_cache") + ")";
    }
    private string OriginLabel(string key)
    {
        string origin;
        dependencyOrigins.TryGetValue(key, out origin);
        if (origin == "installed") return "Installed by OCR Simple GUI at setup";
        if (origin == "preexisting") return "Already present before setup";
        return "Origin unknown";
    }
    private void AddSharedRemovalWarning(List<string> warnings, CheckBox choice, string key, string name)
    {
        if (choice.Checked) warnings.Add(name + " (" + OriginLabel(key) + ")");
    }
    private bool ConfirmSharedRemoval()
    {
        var warnings = new List<string>();
        AddSharedRemovalWarning(warnings, removeUv, "uv", "uv");
        if (removePython.Checked)
        {
            string pythonOrigin;
            dependencyOrigins.TryGetValue("python", out pythonOrigin);
            warnings.Add("All Python versions managed by uv, including versions other apps may use" +
                (pythonOrigin == "installed" || pythonOrigin == "preexisting" ? "" : ". Setup could not verify who installed OCR's Python."));
        }
        AddSharedRemovalWarning(warnings, removeUvCache, "uv_cache", "uv package cache");
        AddSharedRemovalWarning(warnings, removeCache, "uv_cache", "Unused uv packages");
        if (warnings.Count > 0 && MessageBox.Show(this,
            "Other apps may use the following items. Remove them anyway?\r\n\r\n" + String.Join("\r\n", warnings),
            Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return false;
        if (removeVcRuntime.Enabled && removeVcRuntime.Checked && MessageBox.Show(this,
            "Microsoft provides the Visual C++ runtime, and many Windows apps use it. Removing it can stop other apps from working. Keep it unless you need to remove it.\r\n\r\n" +
            "Windows may ask for administrator permission. Remove the runtime along with OCR Simple GUI?",
            "Remove the Visual C++ runtime?", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            removeVcRuntime.Checked = false;
        return true;
    }
    private string PrepareInstallScript()
    {
        if (scratch == null)
        {
            string directory = Path.Combine(Path.GetTempPath(), "pdomain-setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(directory);
            scratch = directory;
            File.WriteAllText(Path.Combine(scratch, ".nobackup"), "");
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
                archive.ExtractToDirectory(Path.Combine(scratch, "payload"));
        }
        return Path.Combine(scratch, "payload", "install-desktop.ps1");
    }
    private static void ShowInstallDependency(CheckBox box, string name, Dictionary<string, string> results, string key, bool optional)
    {
        string state;
        if (results == null || !results.TryGetValue(key, out state)) state = "unknown";
        bool present = state == "present" || state == "present-unverified";
        box.Checked = !present;
        box.Enabled = optional && results != null && !present;
        string label = state == "present" ? "Already installed" :
            state == "present-unverified" ? "Already installed, version checked during setup" :
            state == "update" ? "Update required" :
            results == null ? "Checking" : optional ? (state == "unknown" ? "Cache status unknown" : "Optional") :
            state == "unknown" ? "Setup will check" : "Required";
        box.Text = name + " (" + label + ")";
    }
    private void ShowInstallDependencies(Dictionary<string, string> results)
    {
        ShowInstallDependency(installUv, "uv", results, "uv", false);
        ShowInstallDependency(installPython, "Python for OCR Simple GUI (uv downloads it if needed)", results, "python", false);
        ShowInstallDependency(installVcRuntime, "Microsoft Visual C++ Redistributable (x64)", results, "vc_runtime", false);
        ShowInstallDependency(installModels, "Pre-download DocTR OCR and page layout model files", results, "models", true);
    }
    private async Task PrepareRuntime()
    {
        running = true;
        prepareRuntime.Enabled = close.Enabled = false;
        progress.Style = ProgressBarStyle.Marquee;
        status.Text = "Installing the Microsoft Visual C++ runtime. Windows may ask for administrator permission.";
        int result = 1;
        try
        {
            using (var child = Process.Start(Program.PowerShell(PrepareInstallScript(), "-PrepareVcRuntime")))
            {
                child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) { Append(e.Data); };
                child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { Append(e.Data); };
                child.BeginOutputReadLine(); child.BeginErrorReadLine();
                await Task.Run(() => child.WaitForExit());
                result = child.ExitCode;
            }
        }
        catch (Exception error) { Append(error.Message); }
        finally { running = false; progress.Style = ProgressBarStyle.Blocks; }
        await ProbeInstallDependencies(true);
        if (result == 1602) status.Text = "Visual C++ installation was cancelled. Install the runtime when you are ready.";
        else if (result != 0 && result != 3010) status.Text = "Visual C++ installation did not finish. See the setup log and try again.";
    }
    private async Task ProbeInstallDependencies(bool preserveChoices = false)
    {
        bool selectedModels = installModels.Checked;
        bool selectedUpdates = automaticUpdateChecks.Checked;
        checkingDependencies = true;
        action.Enabled = prepareRuntime.Enabled = false;
        close.Enabled = false;
        var results = new Dictionary<string, string>();
        try
        {
            using (var child = Process.Start(Program.PowerShell(PrepareInstallScript(), "-DependencyStatus")))
            {
                var output = child.StandardOutput.ReadToEndAsync();
                var errors = child.StandardError.ReadToEndAsync();
                bool exited = await Task.Run(() => child.WaitForExit(15000));
                if (!exited)
                {
                    try { child.Kill(); }
                    catch (InvalidOperationException) { }
                    Append("The dependency check timed out. Setup will check required items during installation.");
                }
                else if (child.ExitCode == 0)
                {
                    results = new JavaScriptSerializer().Deserialize<Dictionary<string, string>>(await output) ?? results;
                }
                else
                    Append((await errors).Trim());
                if (exited) await Task.WhenAll(output, errors);
            }
        }
        catch (Exception error) { Append(error.Message); }
        finally { checkingDependencies = false; }
        if (IsDisposed) return;
        ShowInstallDependencies(results);
        string updateChecks;
        if (preserveChoices)
        {
            if (installModels.Enabled) installModels.Checked = selectedModels;
            automaticUpdateChecks.Checked = selectedUpdates;
        }
        else if (results.TryGetValue("auto_check_updates", out updateChecks) && (updateChecks == "enabled" || updateChecks == "disabled"))
        {
            automaticUpdateChecks.Checked = updateChecks == "enabled";
            automaticUpdateChoiceKnown = true;
        }
        automaticUpdateChecks.Enabled = true;
        string runtime;
        results.TryGetValue("vc_runtime", out runtime);
        prepareRuntime.Visible = runtime == "required" || runtime == "update";
        prepareRuntime.Enabled = prepareRuntime.Visible;
        status.Text = runtime == "present"
            ? "Visual C++ is ready. Install OCR Simple GUI for this Windows account. The NVIDIA driver is managed separately."
            : runtime == "runtime-restart-required" ? "Restart Windows before installing OCR Simple GUI."
            : prepareRuntime.Visible ? "Install the Microsoft Visual C++ Redistributable (x64) before installing OCR Simple GUI. Windows may ask for administrator permission."
            : "Setup could not verify Visual C++. Close and reopen Setup to try the check again.";
        close.Enabled = true;
        action.Enabled = runtime == "present";
    }
    private void RefreshUvChoices()
    {
        if (!uninstall || running || complete) return;
        removeUv.Enabled = offerUvRemoval;
        removePython.Enabled = offerPythonRemoval && !removeUv.Checked;
        removeCache.Enabled = offerPrune && !removeUvCache.Checked && !removeUv.Checked;
        removeUvCache.Enabled = offerCacheRemoval && !removeCache.Checked && !removeUv.Checked;
        RefreshRemovalWarning();
    }
    private void RefreshRemovalWarning()
    {
        if (!uninstall || running || complete) return;
        var removals = new List<string> { "OCR Simple GUI" };
        if (removeData.Checked) removals.Add("its projects, uploads, outputs, and settings");
        if (removeModels.Checked) removals.Add("eligible OCR model files");
        if (removeSuite.Checked) removals.Add("the pdomain app registry and interface preferences");
        if (removeVcRuntime.Checked) removals.Add("the Visual C++ runtime");
        if (removeUv.Checked) removals.Add("uv");
        if (removePython.Checked) removals.Add("all uv-managed Python versions");
        if (removeUvCache.Checked) removals.Add("the full uv package cache");
        if (removeCache.Checked) removals.Add("unused packages in the uv cache");

        string suite = "The shared pdomain registry tracks installed pdomain apps and stores their shared interface preferences." +
            (removeSuite.Checked ? "" : " It stays.");
        string data = removeData.Checked ? "" : " Projects, uploads, outputs, and app settings stay.";
        string models = removeModels.Checked ? " Shared and unverified model files stay." : " Downloaded models stay.";
        string tools = removeUv.Checked || removePython.Checked
            ? " Other tools that depend on uv or its Python can stop working." : "";
        string cache = removeCache.Checked || removeUvCache.Checked ? " Future installs may need to download packages again." : "";
        string runtime = removeVcRuntime.Checked ? " Windows may ask for administrator permission." : "";
        status.Text = "Will remove " + String.Join(", ", removals) + ". " + suite + data + models + tools + cache + runtime + " GPU drivers stay.";
    }
    private static bool RunsInstalledBootstrapper()
    {
        return String.Equals(Path.GetFullPath(Application.ExecutablePath),
            Path.Combine(Program.InstallRoot, "OCR-Simple-GUI.exe"), StringComparison.OrdinalIgnoreCase);
    }
    private string RemovalArguments()
    {
        string arguments = "-Yes -ManifestPath \"" + Path.Combine(Program.InstallRoot, "install-manifest.json") + "\"";
        if (RunsInstalledBootstrapper()) arguments += " -DeferBootstrapperRemoval";
        if (deleteData) arguments += " -RemoveData";
        if (deleteModels) arguments += " -RemoveModels -ModelCleanupToken " + modelCleanupToken;
        if (deleteSuite) arguments += " -RemoveSuite";
        if (deleteCache) arguments += " -PruneCache";
        if (deleteVcRuntime) arguments += " -RemoveVcRuntime";
        if (removeUv.Checked) arguments += " -RemoveUv";
        if (removePython.Checked) arguments += " -RemoveUvPython";
        if (removeUvCache.Checked) arguments += " -RemoveUvCache";
        return arguments;
    }
    private void BeginSuiteProbe()
    {
        string script = Path.Combine(Program.InstallRoot, "uninstall.ps1");
        if (!File.Exists(script)) { FinishSuiteProbe("unchecked", ""); return; }
        var buffer = new StringBuilder();
        try
        {
            var child = new Process { StartInfo = Program.PowerShell(script, "-SuiteStatus"), EnableRaisingEvents = true };
            child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) lock (buffer) buffer.AppendLine(e.Data); };
            child.Exited += delegate
            {
                child.WaitForExit();
                int code = child.ExitCode;
                string text = buffer.ToString();
                child.Dispose();
                string outcome = code != 0 ? "unchecked" : (HasLine(text, "last-app") ? "last-app" : "suite-stays");
                BeginInvoke((Action)delegate { FinishSuiteProbe(outcome, code == 0 ? text : ""); });
            };
            child.Start();
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
        }
        catch (Exception) { FinishSuiteProbe("unchecked", ""); }
    }
    private static bool HasLine(string text, string line)
    {
        if (text == null) return false;
        string[] lines = text.Split(new[] { "\r\n", "\n", "\r" }, StringSplitOptions.None);
        foreach (string raw in lines)
        {
            if (raw.Trim() == line) return true;
        }
        return false;
    }
    private void FinishSuiteProbe(string outcome, string text)
    {
        if (IsDisposed || running || complete) return;
        removeSuite.Visible = outcome == "last-app";
        removeSuite.Checked = outcome == "last-app";
        offerPrune = HasLine(text, "virtual-env") || HasLine(text, "tool-install");
        offerUvRemoval = HasLine(text, "uv-removal-eligible");
        offerPythonRemoval = HasLine(text, "uv-python-removal-eligible");
        offerCacheRemoval = HasLine(text, "uv-cache-removal-eligible");
        removeCache.Visible = offerPrune;
        removeCache.Checked = false;
        string runtimeVersion = Regex.Match(text, @"(?m)^vc-runtime-eligible ([0-9.]+)\r?$").Groups[1].Value;
        offerRuntimeRemoval = runtimeVersion.Length != 0;
        removeVcRuntime.Enabled = offerRuntimeRemoval;
        removeVcRuntime.Text = offerRuntimeRemoval
            ? "Remove the Microsoft Visual C++ Redistributable " + runtimeVersion + " (x64)"
            : "Microsoft Visual C++ Redistributable (x64) stays. No verified exclusive ownership.";
        Match modelPreview = Regex.Match(text, @"(?m)^model-cleanup ([0-9a-f]{64}) ([1-9][0-9]*)\r?$");
        modelCleanupToken = null;
        removeModels.Checked = false;
        if (modelPreview.Success && Int32.TryParse(modelPreview.Groups[2].Value, out modelCleanupCount))
            modelCleanupToken = modelPreview.Groups[1].Value;
        removeModels.Enabled = !String.IsNullOrEmpty(modelCleanupToken);
        removeModels.Text = removeModels.Enabled
            ? "Also remove " + modelCleanupCount + (modelCleanupCount == 1 ? " eligible OCR model file" : " eligible OCR model files")
            : "Downloaded OCR models stay. No verified files exclusive to this app.";
        foreach (Match path in Regex.Matches(text, @"(?m)^model-path ([^\r\n]+)"))
            Append(path.Groups[1].Value);
        action.Enabled = true;
        RefreshUvChoices();
    }
    private void BeginOperation()
    {
        if (uninstall && !ConfirmSharedRemoval()) return;
        deleteVcRuntime = removeVcRuntime.Enabled && removeVcRuntime.Checked;
        Append(StepPrefix + (uninstall ? "Uninstall" : "Setup"));
        running = true; action.Enabled = false; close.Enabled = false; progress.Style = ProgressBarStyle.Marquee;
        if (uninstall) { deleteData = removeData.Checked; deleteModels = removeModels.Enabled && removeModels.Checked; deleteSuite = removeSuite.Visible && removeSuite.Checked; deleteCache = removeCache.Visible && removeCache.Checked; removeData.Enabled = false; removeModels.Enabled = false; removeSuite.Enabled = false; removeCache.Enabled = false; removeVcRuntime.Enabled = false; }
        removeUv.Enabled = removePython.Enabled = removeUvCache.Enabled = false;
        bool allowModelChoice = installModels.Enabled;
        installModels.Enabled = false;
        automaticUpdateChecks.Enabled = false;
        status.Text = uninstall ? "Removing OCR Simple GUI and checked items." + (removeVcRuntime.Checked ? " Windows may ask for administrator permission to remove the Microsoft runtime." : "") + (deleteCache ? " The next install will take longer." : "") : "Installing. First installation can take several minutes. Permission requests appear separately.";
        try
        {
            string script = uninstall ? Path.Combine(Program.InstallRoot, "uninstall.ps1") : PrepareInstallScript();
            string arguments = uninstall ? RemovalArguments() : "-BootstrapperPath \"" + Application.ExecutablePath + "\"";
            if (!uninstall && !installModels.Checked) arguments += " -SkipModels";
            if (!uninstall && automaticUpdateChoiceKnown)
                arguments += " -AutomaticUpdateChecks " + (automaticUpdateChecks.Checked ? "enabled" : "disabled");
            var child = new Process { StartInfo = Program.PowerShell(script, arguments), EnableRaisingEvents = true };
            child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) { Append(e.Data); };
            child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { Append(e.Data); };
            child.Exited += delegate { child.WaitForExit(); int code = child.ExitCode; child.Dispose(); BeginInvoke((Action)delegate { Finish(code, allowModelChoice); }); };
            child.Start(); child.BeginOutputReadLine(); child.BeginErrorReadLine();
        }
        catch (Exception error) { Append(error.Message); Finish(1, allowModelChoice); }
    }
    private async void Finish(int code, bool allowModelChoice)
    {
        if (!uninstall) SaveInstallLog();
        running = false; close.Enabled = true; action.Enabled = true; progress.Style = ProgressBarStyle.Blocks;
        if (code != 0 && code != 3010)
        {
            if (uninstall)
            {
                removeData.Enabled = removeSuite.Enabled = true;
                removeModels.Enabled = !String.IsNullOrEmpty(modelCleanupToken);
                removeVcRuntime.Enabled = offerRuntimeRemoval;
                RefreshUvChoices();
            }
            else
            {
                installModels.Enabled = allowModelChoice;
                automaticUpdateChecks.Enabled = true;
                await ProbeInstallDependencies(true);
                if (!action.Enabled) return;
            }
            if (!uninstall && code == 1602)
            {
                status.Text = "Visual C++ installation was cancelled. Select Retry to continue setup. OCR needs the runtime.";
                action.Text = "Retry";
                return;
            }
            status.Text = uninstall && (deleteData || deleteModels || deleteSuite || deleteCache || removeVcRuntime.Checked || removeUv.Checked || removePython.Checked || removeUvCache.Checked)
                ? "Removing the checked items did not finish. See the details below. Retry finishes what remains. Anything already deleted stays deleted."
                : "The operation failed. See the details below, then Retry. Your work is kept.";
            action.Text = "Retry";
            return;
        }
        complete = true; progress.Value = 100; close.Text = "Close";
        status.Text = uninstall ? ScriptSummary() : "OCR Simple GUI is installed. Use its Start menu icon to launch the app. Browser-installed icons require starting this native app first.";
        action.Text = "Open app"; action.Visible = !uninstall;
        if (code == 3010)
        {
            status.Text = "OCR Simple GUI is installed. The Microsoft runtime requires a Windows restart before OCR can run. Restart when convenient, then use the Start menu icon." +
                (installModels.Checked ? " The app will check and download missing model files before OCR." : "");
            action.Visible = false;
        }
        if (uninstall)
        {
            string exe = Application.ExecutablePath;
            if (RunsInstalledBootstrapper())
            {
                string escaped = exe.Replace("'", "''");
                string cleanup = "Wait-Process -Id " + Process.GetCurrentProcess().Id + " -ErrorAction SilentlyContinue; Remove-Item -LiteralPath '" + escaped + "' -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath '" + Program.InstallRoot.Replace("'", "''") + "' -ErrorAction SilentlyContinue";
                var cleanupInfo = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                    "-NoProfile -NonInteractive -EncodedCommand " + Convert.ToBase64String(Encoding.Unicode.GetBytes(cleanup)))
                {
                    UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory
                };
                Process.Start(cleanupInfo);
            }
        }
    }
}
