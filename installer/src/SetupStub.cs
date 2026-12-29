// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2026 Michał Chałupczak (@jogin87)
// Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("AC AIOCR Book Reader Setup")]
[assembly: AssemblyDescription("AC AIOCR Book Reader v2.2.1 — Multilingual Installer (EN/PL/RU/ZH)")]
[assembly: AssemblyCompany("Aquarius Codex")]
[assembly: AssemblyProduct("AC AIOCR Book Reader")]
[assembly: AssemblyVersion("2.2.1.0")]
[assembly: AssemblyFileVersion("2.2.1.0")]

namespace AquariusCodex.Setup
{
    internal sealed class SliceStream : Stream
    {
        private readonly Stream _inner;
        private readonly long _offset;
        private readonly long _length;
        private long _pos;

        public SliceStream(Stream inner, long offset, long length)
        {
            _inner = inner;
            _offset = offset;
            _length = length;
            _inner.Seek(_offset, SeekOrigin.Begin);
        }

        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return _length; } }

        public override long Position
        {
            get { return _pos; }
            set { Seek(value, SeekOrigin.Begin); }
        }

        public override void Flush() { }

        public override int Read(byte[] buffer, int offset, int count)
        {
            long rem = _length - _pos;
            if (rem <= 0) return 0;
            if (count > rem) count = (int)rem;
            _inner.Seek(_offset + _pos, SeekOrigin.Begin);
            int got = _inner.Read(buffer, offset, count);
            _pos += got;
            return got;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long next = _pos;
            if (origin == SeekOrigin.Begin) next = offset;
            else if (origin == SeekOrigin.Current) next = _pos + offset;
            else if (origin == SeekOrigin.End) next = _length + offset;
            if (next < 0) next = 0;
            if (next > _length) next = _length;
            _pos = next;
            _inner.Seek(_offset + _pos, SeekOrigin.Begin);
            return _pos;
        }

        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }

    internal sealed class InstallOptions
    {
        public string TargetDir = "";
        public string UiLang = "pl";
        public bool ShortcutDesktop = true;
        public bool ShortcutStartMenu = true;
        public bool ShortcutSendTo = true;
        public bool RegisterUninstall = true;
        public bool LaunchAfter = true;
    }

    internal static class InstallerEngine
    {
        public const string MagicTag = "ACBRSET2";
        public const string AppVersion = "2.2.1";
        public const string RegistryKeyPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AC_AIOCR_Book_Reader";

        public static string DefaultInstallDir()
        {
            try
            {
                using (RegistryKey rk = Registry.CurrentUser.OpenSubKey(RegistryKeyPath, false))
                {
                    if (rk != null)
                    {
                        string prev = rk.GetValue("InstallLocation") as string;
                        if (!string.IsNullOrWhiteSpace(prev))
                            return prev;
                    }
                }
            }
            catch { }

            string localPrograms = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                "AC AIOCR Book Reader"
            );
            return localPrograms;
        }

        public static bool LocateOverlayPayload(string setupExePath, out long offset, out long length)
        {
            offset = 0;
            length = 0;
            using (FileStream fs = new FileStream(setupExePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (fs.Length < 32) return false;
                fs.Seek(-24, SeekOrigin.End);
                byte[] trailer = new byte[24];
                if (fs.Read(trailer, 0, 24) != 24) return false;
                string magic = Encoding.ASCII.GetString(trailer, 16, 8);
                if (magic != MagicTag) return false;
                offset = BitConverter.ToInt64(trailer, 0);
                length = BitConverter.ToInt64(trailer, 8);
                return offset > 0 && length > 0 && (offset + length + 24) == fs.Length;
            }
        }

        public static void RunInstall(string setupExePath, InstallOptions opts, Action<int, string> onProgress)
        {
            long offset, length;
            if (!LocateOverlayPayload(setupExePath, out offset, out length))
                throw new InvalidOperationException("Installer payload signature (ACBRSET2) not found.");

            string dstRoot = Path.GetFullPath(opts.TargetDir);
            foreach (Process p in Process.GetProcessesByName("AC_AIOCR_Book_Reader"))
            {
                try
                {
                    string pFile = (p.MainModule != null) ? p.MainModule.FileName : "";
                    if (!string.IsNullOrEmpty(pFile) && pFile.StartsWith(dstRoot, StringComparison.OrdinalIgnoreCase))
                    {
                        p.Kill();
                        p.WaitForExit(3000);
                    }
                }
                catch { }
            }

            Directory.CreateDirectory(dstRoot);
            Directory.CreateDirectory(Path.Combine(dstRoot, "logs"));
            Directory.CreateDirectory(Path.Combine(dstRoot, "Wyniki"));
            Directory.CreateDirectory(Path.Combine(dstRoot, "_cache"));

            long totalExtractedBytes = 0;
            using (FileStream fs = new FileStream(setupExePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SliceStream slice = new SliceStream(fs, offset, length))
            using (ZipArchive zf = new ZipArchive(slice, ZipArchiveMode.Read))
            {
                int count = Math.Max(1, zf.Entries.Count);
                for (int i = 0; i < zf.Entries.Count; i++)
                {
                    ZipArchiveEntry entry = zf.Entries[i];
                    string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                    if (rel.StartsWith("AC AIOCR Book Reader" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    {
                        rel = rel.Substring(("AC AIOCR Book Reader" + Path.DirectorySeparatorChar).Length);
                    }
                    if (string.IsNullOrWhiteSpace(rel)) continue;

                    string fullDst = Path.GetFullPath(Path.Combine(dstRoot, rel));
                    if (!fullDst.StartsWith(dstRoot, StringComparison.OrdinalIgnoreCase))
                        continue;

                    if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(fullDst);
                        continue;
                    }

                    string parentDir = Path.GetDirectoryName(fullDst);
                    if (!string.IsNullOrEmpty(parentDir))
                        Directory.CreateDirectory(parentDir);

                    int pct = Math.Min(94, 4 + (int)Math.Round(90.0 * (i + 1) / count));
                    if (onProgress != null) onProgress(pct, rel);

                    using (Stream srcStream = entry.Open())
                    using (FileStream outStream = new FileStream(fullDst, FileMode.Create, FileAccess.Write, FileShare.None))
                    {
                        srcStream.CopyTo(outStream);
                    }
                    totalExtractedBytes += entry.Length;
                }
            }

            // Zapisz wybrany w instalatorze jezyk UI (en / pl / ru / zh) dla programu
            string uiCfg = Path.Combine(dstRoot, "_cache", "ui_lang.json");
            File.WriteAllText(uiCfg, "{\"lang\": \"" + opts.UiLang + "\"}", new UTF8Encoding(false));

            string mainExe = Path.Combine(dstRoot, "AC_AIOCR_Book_Reader.exe");
            string uninstExe = Path.Combine(dstRoot, "Uninstall.exe");
            List<string> createdShortcuts = new List<string>();

            if (opts.ShortcutDesktop)
            {
                string lnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "AC AIOCR Book Reader.lnk");
                if (TryCreateShortcut(lnk, mainExe, dstRoot, "AC AIOCR Book Reader — Local Scan & Book OCR"))
                    createdShortcuts.Add(lnk);
            }

            if (opts.ShortcutStartMenu)
            {
                string smFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "AC AIOCR Book Reader");
                Directory.CreateDirectory(smFolder);
                string lnkMain = Path.Combine(smFolder, "AC AIOCR Book Reader.lnk");
                if (TryCreateShortcut(lnkMain, mainExe, dstRoot, "AC AIOCR Book Reader — Local Scan & Book OCR"))
                    createdShortcuts.Add(lnkMain);
                if (File.Exists(uninstExe))
                {
                    string lnkUn = Path.Combine(smFolder, "Uninstall AC AIOCR Book Reader.lnk");
                    if (TryCreateShortcut(lnkUn, uninstExe, dstRoot, "Uninstall AC AIOCR Book Reader"))
                        createdShortcuts.Add(lnkUn);
                }
            }

            if (opts.ShortcutSendTo)
            {
                string sendToDir = Environment.GetFolderPath(Environment.SpecialFolder.SendTo);
                if (!string.IsNullOrEmpty(sendToDir) && Directory.Exists(sendToDir))
                {
                    string lnkSend = Path.Combine(sendToDir, "AC AIOCR Book Reader.lnk");
                    if (TryCreateShortcut(lnkSend, mainExe, dstRoot, "Convert scan/book in AC AIOCR Book Reader"))
                        createdShortcuts.Add(lnkSend);
                }
            }

            StringBuilder manifest = new StringBuilder();
            manifest.AppendLine("VERSION:" + AppVersion);
            manifest.AppendLine("LANG:" + opts.UiLang);
            foreach (string s in createdShortcuts)
                manifest.AppendLine("SHORTCUT:" + s);
            File.WriteAllText(Path.Combine(dstRoot, "install_manifest.txt"), manifest.ToString(), new UTF8Encoding(false));

            if (opts.RegisterUninstall)
            {
                RegisterInWindowsUninstall(dstRoot, mainExe, uninstExe, totalExtractedBytes);
            }

            if (onProgress != null) onProgress(100, "OK");
        }

        private static bool TryCreateShortcut(string lnkPath, string targetExe, string workDir, string description)
        {
            try
            {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return false;
                object shell = Activator.CreateInstance(shellType);
                object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
                Type scType = sc.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetExe });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { targetExe + ",0" });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { description });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
                return true;
            }
            catch
            {
                return false;
            }
        }

        private static void RegisterInWindowsUninstall(string dstRoot, string mainExe, string uninstExe, long totalBytes)
        {
            try
            {
                using (RegistryKey rk = Registry.CurrentUser.CreateSubKey(RegistryKeyPath))
                {
                    if (rk == null) return;
                    rk.SetValue("DisplayName", "AC AIOCR Book Reader", RegistryValueKind.String);
                    rk.SetValue("DisplayVersion", AppVersion, RegistryValueKind.String);
                    rk.SetValue("Publisher", "Aquarius Codex", RegistryValueKind.String);
                    rk.SetValue("DisplayIcon", mainExe + ",0", RegistryValueKind.String);
                    rk.SetValue("InstallLocation", dstRoot, RegistryValueKind.String);
                    rk.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"), RegistryValueKind.String);
                    rk.SetValue("UninstallString", "\"" + uninstExe + "\"", RegistryValueKind.String);
                    rk.SetValue("QuietUninstallString", "\"" + uninstExe + "\" /S", RegistryValueKind.String);
                    rk.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    rk.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    int sizeKb = (int)Math.Max(1024L, totalBytes / 1024L);
                    rk.SetValue("EstimatedSize", sizeKb, RegistryValueKind.DWord);
                }
            }
            catch { }
        }
    }

    internal sealed class HudSetupForm : Form
    {
        private static readonly Color BgDark = Color.FromArgb(7, 21, 38);
        private static readonly Color BgHeader = Color.FromArgb(12, 34, 58);
        private static readonly Color BgCard = Color.FromArgb(11, 29, 50);
        private static readonly Color CyanHud = Color.FromArgb(56, 189, 248);
        private static readonly Color GoldHud = Color.FromArgb(245, 199, 84);
        private static readonly Color GreenHud = Color.FromArgb(52, 211, 153);
        private static readonly Color TextLight = Color.FromArgb(228, 242, 255);
        private static readonly Color TextMuted = Color.FromArgb(150, 190, 224);

        private string _lang = "pl";
        private bool _installing;

        private readonly ToolTip _tip = new ToolTip();
        private readonly Dictionary<string, Button> _langBtns = new Dictionary<string, Button>();
        private readonly Label _lblSub = new Label();
        private readonly Label _lblDirCaption = new Label();
        private readonly TextBox _txtDir = new TextBox();
        private readonly Button _btnBrowse = new Button();
        private readonly Label _lblSpace = new Label();
        private readonly Label _lblOptsCaption = new Label();
        private readonly CheckBox _chkDesktop = new CheckBox();
        private readonly CheckBox _chkStartMenu = new CheckBox();
        private readonly CheckBox _chkSendTo = new CheckBox();
        private readonly CheckBox _chkRegistry = new CheckBox();
        private readonly CheckBox _chkLaunch = new CheckBox();
        private readonly Panel _progOuter = new Panel();
        private readonly Panel _progFill = new Panel();
        private readonly Label _lblStatus = new Label();
        private readonly Button _btnInstall = new Button();
        private readonly Button _btnCancel = new Button();

        private static readonly Dictionary<string, Dictionary<string, string>> L =
            new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase)
            {
                { "pl", new Dictionary<string, string>
                {
                    { "win", "Instalator — AC AIOCR Book Reader v2.2.1" },
                    { "sub", "Lokalny czytnik skanów PDF i książek (Tesseract + PP-OCRv6 · DOCX / EPUB 3 / PDF / HTML / MD)" },
                    { "dir", "📂 Folder docelowy instalacji:" },
                    { "browse", "Zmień..." },
                    { "opts", "⚙️ Opcje instalacji i integracji z systemem Windows:" },
                    { "desktop", "Utwórz skrót na Pulpicie" },
                    { "start", "Utwórz skróty w Menu Start" },
                    { "sendto", "Dodaj do menu „Wyślij do” (prawy przycisk myszy na skanie PDF / zdjęciu)" },
                    { "reg", "Zarejestruj deinstalator w ustawieniach „Zainstalowane aplikacje” Windows" },
                    { "launch", "Uruchom AC AIOCR Book Reader po zakończeniu instalacji" },
                    { "ready", "Gotowy do instalacji (100% offline, bez uprawnień administratora)" },
                    { "install", "▶ ZAINSTALUJ" },
                    { "cancel", "Anuluj" },
                    { "close", "Zakończ" },
                    { "unpack", "Rozpakowywanie ({0}%): {1}" },
                    { "done", "✅ Instalacja zakończona pomyślnie!" },
                    { "done_box", "AC AIOCR Book Reader v2.2.1 został zainstalowany w:\n{0}" },
                    { "space", "Wymagane miejsce: ~225 MB · Wolne na dysku: {0}" },
                    { "tip_dir", "Wskaż folder instalacji (np. domyślny folder użytkownika lub katalog obok Aquarius Codex Politico / AC PRO)" },
                    { "tip_browse", "Wybierz inny folder docelowy na dysku" },
                    { "tip_desktop", "Tworzy ikonę AC AIOCR Book Reader na Pulpicie (możesz przeciągać na nią pliki PDF i zdjęcia)" },
                    { "tip_start", "Dodaje skrót programu oraz deinstalatora do Menu Start systemu Windows" },
                    { "tip_sendto", "Pozwala kliknąć prawym przyciskiem dowolny plik PDF w Eksploratorze i wybrać Wyślij do → AC AIOCR Book Reader" },
                    { "tip_reg", "Dodaje wpis do panelu Zainstalowane aplikacje Windows wraz z plikiem Uninstall.exe" },
                    { "tip_launch", "Automatycznie otwiera interfejs HUD w wybranym wyżej języku zaraz po instalacji" },
                    { "tip_install", "Rozpocznij instalację programu wraz ze słownikami OCR (pol, eng), katalogiem lang/ i silnikiem PP-OCRv6" }
                }},
                { "en", new Dictionary<string, string>
                {
                    { "win", "Setup — AC AIOCR Book Reader v2.2.1" },
                    { "sub", "100% Local PDF Scan & Book Reader (Tesseract + PP-OCRv6 · DOCX / EPUB 3 / PDF / HTML / MD)" },
                    { "dir", "📂 Destination installation folder:" },
                    { "browse", "Browse..." },
                    { "opts", "⚙️ Installation & Windows Integration Options:" },
                    { "desktop", "Create a Desktop shortcut" },
                    { "start", "Create Start Menu shortcuts" },
                    { "sendto", "Add to Windows 'Send to' context menu (right-click any PDF / image)" },
                    { "reg", "Register uninstaller in Windows 'Installed Apps'" },
                    { "launch", "Launch AC AIOCR Book Reader when setup finishes" },
                    { "ready", "Ready to install (100% offline, no administrator privileges required)" },
                    { "install", "▶ INSTALL NOW" },
                    { "cancel", "Cancel" },
                    { "close", "Finish" },
                    { "unpack", "Extracting ({0}%): {1}" },
                    { "done", "✅ Installation completed successfully!" },
                    { "done_box", "AC AIOCR Book Reader v2.2.1 has been installed to:\n{0}" },
                    { "space", "Required space: ~225 MB · Free on drive: {0}" },
                    { "tip_dir", "Target installation path (default user folder or next to Aquarius Codex Politico / AC PRO Translator)" },
                    { "tip_browse", "Choose a custom destination folder on disk" },
                    { "tip_desktop", "Creates a Desktop shortcut (you can also drag & drop PDF scans directly onto it)" },
                    { "tip_start", "Adds application and uninstaller shortcuts to the Windows Start Menu" },
                    { "tip_sendto", "Lets you right-click any PDF or scan in File Explorer and choose Send to → AC AIOCR Book Reader" },
                    { "tip_reg", "Registers Uninstall.exe in Windows Settings → Installed Apps" },
                    { "tip_launch", "Automatically opens the HUD interface in your chosen language when setup finishes" },
                    { "tip_install", "Install AC AIOCR Book Reader with OCR dictionaries (pol, eng), lang/ packs, and PP-OCRv6 engine" }
                }},
                { "ru", new Dictionary<string, string>
                {
                    { "win", "Установка — AC AIOCR Book Reader v2.2.1" },
                    { "sub", "Локальное чтение сканов PDF и книг (Tesseract + PP-OCRv6 · DOCX / EPUB 3 / PDF / HTML / MD)" },
                    { "dir", "📂 Папка установки:" },
                    { "browse", "Обзор..." },
                    { "opts", "⚙️ Параметры установки и интеграции с Windows:" },
                    { "desktop", "Создать ярлык на Рабочем столе" },
                    { "start", "Создать ярлыки в меню «Пуск»" },
                    { "sendto", "Добавить в меню «Отправить» (правый клик по PDF / изображению)" },
                    { "reg", "Зарегистрировать программу и деинсталлятор в «Установленных приложениях» Windows" },
                    { "launch", "Запустить AC AIOCR Book Reader после завершения установки" },
                    { "ready", "Готов к установке (100% офлайн, права администратора не требуются)" },
                    { "install", "▶ УСТАНОВИТЬ" },
                    { "cancel", "Отмена" },
                    { "close", "Готово" },
                    { "unpack", "Распаковка ({0}%): {1}" },
                    { "done", "✅ Установка успешно завершена!" },
                    { "done_box", "AC AIOCR Book Reader v2.2.1 установлен в папку:\n{0}" },
                    { "space", "Требуется места: ~225 МБ · Свободно на диске: {0}" },
                    { "tip_dir", "Укажите папку установки (папка пользователя или рядом с Aquarius Codex Politico / AC PRO)" },
                    { "tip_browse", "Выбрать другую папку на диске" },
                    { "tip_desktop", "Создаёт ярлык на Рабочем столе (на него можно перетаскивать PDF-сканы и изображения)" },
                    { "tip_start", "Добавляет ярлыки программы и удаления в меню «Пуск»" },
                    { "tip_sendto", "Позволяет отправить любой PDF-скан из Проводника через меню Отправить → AC AIOCR Book Reader" },
                    { "tip_reg", "Регистрирует Uninstall.exe в списке установленных программ Windows" },
                    { "tip_launch", "Автоматически открывает интерфейс HUD на выбранном языке сразу после установки" },
                    { "tip_install", "Начать установку программы со словарями OCR, языками интерфейса lang/ и движком PP-OCRv6" }
                }},
                { "zh", new Dictionary<string, string>
                {
                    { "win", "安装向导 — AC AIOCR Book Reader v2.2.1" },
                    { "sub", "100% 本地离线 PDF 扫描件与书籍识别阅读器 (Tesseract + PP-OCRv6 · DOCX / EPUB 3 / PDF / HTML / MD)" },
                    { "dir", "📂 目标安装文件夹：" },
                    { "browse", "浏览..." },
                    { "opts", "⚙️ 安装选项与 Windows 系统集成：" },
                    { "desktop", "创建桌面快捷方式" },
                    { "start", "创建“开始”菜单快捷方式" },
                    { "sendto", "添加到右键“发送到”菜单（右键点击任意 PDF / 图片即可发送识别）" },
                    { "reg", "在 Windows“已安装的应用”中注册卸载程序 (Uninstall.exe)" },
                    { "launch", "安装完成后立即启动 AC AIOCR Book Reader" },
                    { "ready", "准备就绪（100% 离线安装，无需管理员权限）" },
                    { "install", "▶ 立即安装" },
                    { "cancel", "取消" },
                    { "close", "完成" },
                    { "unpack", "正在解压 ({0}%)：{1}" },
                    { "done", "✅ 安装已成功完成！" },
                    { "done_box", "AC AIOCR Book Reader v2.2.1 已安装至：\n{0}" },
                    { "space", "所需空间：~225 MB · 磁盘可用空间：{0}" },
                    { "tip_dir", "选择安装目录（默认用户目录，或与 Aquarius Codex Politico / AC PRO 相邻的目录）" },
                    { "tip_browse", "浏览并选择磁盘上的自定义目标文件夹" },
                    { "tip_desktop", "在桌面上创建快捷图标（支持将 PDF 扫描件直接拖放到图标上打开）" },
                    { "tip_start", "在 Windows 开始菜单中添加程序与卸载快捷方式" },
                    { "tip_sendto", "支持在资源管理器中右键点击任意 PDF 扫描件并选择“发送到 → AC AIOCR Book Reader”" },
                    { "tip_reg", "在 Windows 设置 → 已安装的应用中注册 Uninstall.exe 卸载程序" },
                    { "tip_launch", "安装完成后自动以当前所选界面语言启动 HUD 主窗口" },
                    { "tip_install", "开始安装主程序、OCR 字库、lang/ 四语包以及 PP-OCRv6 第二核验引擎" }
                }}
            };

        public HudSetupForm(string initialLang, string initialDir)
        {
            _lang = L.ContainsKey(initialLang) ? initialLang.ToLowerInvariant() : "pl";
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            BackColor = BgDark;
            ForeColor = TextLight;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(680, 485);

            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            _tip.BackColor = Color.FromArgb(8, 24, 43);
            _tip.ForeColor = TextLight;
            _tip.InitialDelay = 180;
            _tip.ReshowDelay = 80;

            BuildLayout(initialDir);
            ApplyLang(_lang);
        }

        private void BuildLayout(string initialDir)
        {
            Panel header = new Panel
            {
                Dock = DockStyle.Top,
                Height = 84,
                BackColor = BgHeader
            };
            header.Paint += (s, e) =>
            {
                using (Pen p = new Pen(CyanHud, 1.5f))
                    e.Graphics.DrawLine(p, 0, header.Height - 1, header.Width, header.Height - 1);
            };

            PictureBox picIcon = new PictureBox
            {
                Location = new Point(18, 16),
                Size = new Size(52, 52),
                SizeMode = PictureBoxSizeMode.StretchImage
            };
            if (Icon != null) picIcon.Image = Icon.ToBitmap();
            header.Controls.Add(picIcon);

            Label lblTitle = new Label
            {
                Text = "AC AIOCR BOOK READER  v2.2.1",
                Font = new Font("Segoe UI", 14.5f, FontStyle.Bold),
                ForeColor = Color.White,
                Location = new Point(80, 14),
                Size = new Size(405, 28)
            };
            header.Controls.Add(lblTitle);

            _lblSub.Font = new Font("Segoe UI", 8.75f, FontStyle.Regular);
            _lblSub.ForeColor = TextMuted;
            _lblSub.Location = new Point(81, 44);
            _lblSub.Size = new Size(580, 32);
            header.Controls.Add(_lblSub);

            string[] codes = { "en", "pl", "ru", "zh" };
            int lx = 492;
            foreach (string code in codes)
            {
                string c = code;
                Button b = new Button
                {
                    Text = c.ToUpperInvariant(),
                    Location = new Point(lx, 14),
                    Size = new Size(40, 25),
                    FlatStyle = FlatStyle.Flat,
                    Font = new Font("Segoe UI", 8.5f, FontStyle.Bold),
                    Cursor = Cursors.Hand
                };
                b.FlatAppearance.BorderSize = 1;
                b.Click += (s, e) => { if (!_installing) ApplyLang(c); };
                _langBtns[c] = b;
                header.Controls.Add(b);
                lx += 44;
            }
            Controls.Add(header);

            // Folder docelowy
            _lblDirCaption.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            _lblDirCaption.ForeColor = CyanHud;
            _lblDirCaption.Location = new Point(22, 98);
            _lblDirCaption.Size = new Size(636, 20);
            Controls.Add(_lblDirCaption);

            _txtDir.Location = new Point(22, 122);
            _txtDir.Size = new Size(534, 27);
            _txtDir.BackColor = BgCard;
            _txtDir.ForeColor = Color.White;
            _txtDir.BorderStyle = BorderStyle.FixedSingle;
            _txtDir.Font = new Font("Consolas", 10f);
            _txtDir.Text = string.IsNullOrWhiteSpace(initialDir) ? InstallerEngine.DefaultInstallDir() : initialDir;
            _txtDir.TextChanged += (s, e) => UpdateFreeSpaceLabel();
            Controls.Add(_txtDir);

            _btnBrowse.Location = new Point(564, 120);
            _btnBrowse.Size = new Size(94, 29);
            _btnBrowse.FlatStyle = FlatStyle.Flat;
            _btnBrowse.BackColor = Color.FromArgb(18, 56, 92);
            _btnBrowse.ForeColor = TextLight;
            _btnBrowse.FlatAppearance.BorderColor = CyanHud;
            _btnBrowse.Cursor = Cursors.Hand;
            _btnBrowse.Click += OnBrowseClicked;
            Controls.Add(_btnBrowse);

            _lblSpace.Location = new Point(22, 153);
            _lblSpace.Size = new Size(636, 18);
            _lblSpace.Font = new Font("Segoe UI", 8.5f, FontStyle.Regular);
            _lblSpace.ForeColor = GoldHud;
            Controls.Add(_lblSpace);

            // Karta opcji
            Panel optsCard = new Panel
            {
                Location = new Point(22, 180),
                Size = new Size(636, 178),
                BackColor = BgCard,
                BorderStyle = BorderStyle.FixedSingle
            };

            _lblOptsCaption.Location = new Point(14, 10);
            _lblOptsCaption.Size = new Size(605, 20);
            _lblOptsCaption.Font = new Font("Segoe UI", 9.25f, FontStyle.Bold);
            _lblOptsCaption.ForeColor = CyanHud;
            optsCard.Controls.Add(_lblOptsCaption);

            CheckBox[] boxes = { _chkDesktop, _chkStartMenu, _chkSendTo, _chkRegistry, _chkLaunch };
            int cy = 36;
            foreach (CheckBox cb in boxes)
            {
                cb.Checked = true;
                cb.Location = new Point(18, cy);
                cb.Size = new Size(600, 24);
                cb.ForeColor = TextLight;
                cb.Font = new Font("Segoe UI", 9.25f);
                cb.Cursor = Cursors.Hand;
                optsCard.Controls.Add(cb);
                cy += 27;
            }
            Controls.Add(optsCard);

            // Pasek postepu HUD
            _progOuter.Location = new Point(22, 372);
            _progOuter.Size = new Size(636, 16);
            _progOuter.BackColor = Color.FromArgb(5, 15, 28);
            _progOuter.BorderStyle = BorderStyle.FixedSingle;
            _progFill.Location = new Point(0, 0);
            _progFill.Size = new Size(0, 16);
            _progFill.BackColor = CyanHud;
            _progOuter.Controls.Add(_progFill);
            Controls.Add(_progOuter);

            _lblStatus.Location = new Point(22, 394);
            _lblStatus.Size = new Size(636, 20);
            _lblStatus.Font = new Font("Consolas", 8.75f);
            _lblStatus.ForeColor = GoldHud;
            Controls.Add(_lblStatus);

            // Przyciski akcji
            _btnInstall.Location = new Point(344, 428);
            _btnInstall.Size = new Size(196, 38);
            _btnInstall.FlatStyle = FlatStyle.Flat;
            _btnInstall.BackColor = Color.FromArgb(20, 114, 178);
            _btnInstall.ForeColor = Color.White;
            _btnInstall.FlatAppearance.BorderColor = CyanHud;
            _btnInstall.FlatAppearance.BorderSize = 2;
            _btnInstall.Font = new Font("Segoe UI", 10.5f, FontStyle.Bold);
            _btnInstall.Cursor = Cursors.Hand;
            _btnInstall.Click += OnInstallClicked;
            Controls.Add(_btnInstall);

            _btnCancel.Location = new Point(550, 428);
            _btnCancel.Size = new Size(108, 38);
            _btnCancel.FlatStyle = FlatStyle.Flat;
            _btnCancel.BackColor = Color.FromArgb(24, 44, 68);
            _btnCancel.ForeColor = TextLight;
            _btnCancel.FlatAppearance.BorderColor = Color.FromArgb(80, 120, 160);
            _btnCancel.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            _btnCancel.Cursor = Cursors.Hand;
            _btnCancel.Click += (s, e) => { if (!_installing) Close(); };
            Controls.Add(_btnCancel);
        }

        private void ApplyLang(string code)
        {
            _lang = L.ContainsKey(code) ? code.ToLowerInvariant() : "pl";
            Dictionary<string, string> t = L[_lang];

            foreach (KeyValuePair<string, Button> kv in _langBtns)
            {
                bool active = kv.Key == _lang;
                kv.Value.BackColor = active ? Color.FromArgb(27, 80, 128) : Color.FromArgb(8, 22, 38);
                kv.Value.ForeColor = active ? GoldHud : TextMuted;
                kv.Value.FlatAppearance.BorderColor = active ? GoldHud : CyanHud;
            }

            Text = t["win"];
            _lblSub.Text = t["sub"];
            _lblDirCaption.Text = t["dir"];
            _btnBrowse.Text = t["browse"];
            _lblOptsCaption.Text = t["opts"];
            _chkDesktop.Text = t["desktop"];
            _chkStartMenu.Text = t["start"];
            _chkSendTo.Text = t["sendto"];
            _chkRegistry.Text = t["reg"];
            _chkLaunch.Text = t["launch"];
            if (!_installing)
            {
                _lblStatus.Text = t["ready"];
                _btnInstall.Text = t["install"];
                _btnCancel.Text = t["cancel"];
            }

            _tip.SetToolTip(_txtDir, t["tip_dir"]);
            _tip.SetToolTip(_btnBrowse, t["tip_browse"]);
            _tip.SetToolTip(_chkDesktop, t["tip_desktop"]);
            _tip.SetToolTip(_chkStartMenu, t["tip_start"]);
            _tip.SetToolTip(_chkSendTo, t["tip_sendto"]);
            _tip.SetToolTip(_chkRegistry, t["tip_reg"]);
            _tip.SetToolTip(_chkLaunch, t["tip_launch"]);
            _tip.SetToolTip(_btnInstall, t["tip_install"]);

            UpdateFreeSpaceLabel();
        }

        private void UpdateFreeSpaceLabel()
        {
            string freeStr = "?";
            try
            {
                string root = Path.GetPathRoot(_txtDir.Text.Trim());
                if (!string.IsNullOrEmpty(root))
                {
                    DriveInfo di = new DriveInfo(root);
                    if (di.IsReady)
                    {
                        double gb = di.AvailableFreeSpace / (1024.0 * 1024.0 * 1024.0);
                        freeStr = gb.ToString("0.0") + " GB";
                    }
                }
            }
            catch { }
            _lblSpace.Text = string.Format(L[_lang]["space"], freeStr);
        }

        private void OnBrowseClicked(object sender, EventArgs e)
        {
            if (_installing) return;
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = L[_lang]["dir"];
                dlg.SelectedPath = _txtDir.Text;
                dlg.ShowNewFolderButton = true;
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(dlg.SelectedPath))
                {
                    string picked = dlg.SelectedPath;
                    if (!picked.EndsWith("AC AIOCR Book Reader", StringComparison.OrdinalIgnoreCase))
                        picked = Path.Combine(picked, "AC AIOCR Book Reader");
                    _txtDir.Text = picked;
                }
            }
        }

        private void OnInstallClicked(object sender, EventArgs e)
        {
            if (_installing) return;
            string dst = _txtDir.Text.Trim();
            if (string.IsNullOrEmpty(dst)) return;

            _installing = true;
            _txtDir.Enabled = false;
            _btnBrowse.Enabled = false;
            _chkDesktop.Enabled = false;
            _chkStartMenu.Enabled = false;
            _chkSendTo.Enabled = false;
            _chkRegistry.Enabled = false;
            _chkLaunch.Enabled = false;
            _btnInstall.Enabled = false;
            _btnCancel.Enabled = false;

            InstallOptions opts = new InstallOptions
            {
                TargetDir = dst,
                UiLang = _lang,
                ShortcutDesktop = _chkDesktop.Checked,
                ShortcutStartMenu = _chkStartMenu.Checked,
                ShortcutSendTo = _chkSendTo.Checked,
                RegisterUninstall = _chkRegistry.Checked,
                LaunchAfter = _chkLaunch.Checked
            };

            string setupExe = Assembly.GetExecutingAssembly().Location;
            Thread worker = new Thread(() =>
            {
                try
                {
                    InstallerEngine.RunInstall(setupExe, opts, (pct, item) =>
                    {
                        BeginInvoke((Action)(() =>
                        {
                            _progFill.Width = (int)Math.Round(_progOuter.ClientSize.Width * (pct / 100.0));
                            _lblStatus.Text = string.Format(L[_lang]["unpack"], pct, item);
                        }));
                    });

                    BeginInvoke((Action)(() =>
                    {
                        _progFill.BackColor = GreenHud;
                        _progFill.Width = _progOuter.ClientSize.Width;
                        _lblStatus.ForeColor = GreenHud;
                        _lblStatus.Text = L[_lang]["done"];

                        string installedExe = Path.Combine(opts.TargetDir, "AC_AIOCR_Book_Reader.exe");
                        if (opts.LaunchAfter && File.Exists(installedExe))
                        {
                            try
                            {
                                Process.Start(new ProcessStartInfo(installedExe)
                                {
                                    WorkingDirectory = opts.TargetDir,
                                    UseShellExecute = true
                                });
                            }
                            catch { }
                            Close();
                            return;
                        }

                        MessageBox.Show(this, string.Format(L[_lang]["done_box"], opts.TargetDir), Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                        _installing = false;
                        _btnCancel.Enabled = true;
                        _btnCancel.Text = L[_lang]["close"];
                    }));
                }
                catch (Exception ex)
                {
                    BeginInvoke((Action)(() =>
                    {
                        _installing = false;
                        _lblStatus.ForeColor = Color.FromArgb(248, 113, 113);
                        _lblStatus.Text = "❌ " + ex.Message;
                        _txtDir.Enabled = true;
                        _btnBrowse.Enabled = true;
                        _chkDesktop.Enabled = true;
                        _chkStartMenu.Enabled = true;
                        _chkSendTo.Enabled = true;
                        _chkRegistry.Enabled = true;
                        _chkLaunch.Enabled = true;
                        _btnInstall.Enabled = true;
                        _btnCancel.Enabled = true;
                        MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }));
                }
            });
            worker.IsBackground = true;
            worker.Start();
        }
    }

    internal static class Program
    {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        private static string DetectOsLang()
        {
            string two = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.ToLowerInvariant();
            if (two == "en" || two == "pl" || two == "ru" || two == "zh")
                return two;
            return "en";
        }

        [STAThread]
        private static int Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool silent = false;
            bool noShortcuts = false;
            bool noRegistry = false;
            bool noLaunch = false;
            string customDir = "";
            string lang = DetectOsLang();

            foreach (string raw in args)
            {
                string a = (raw ?? "").Trim();
                if (a.Equals("/S", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/SILENT", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/VERYSILENT", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/QUIET", StringComparison.OrdinalIgnoreCase))
                {
                    silent = true;
                }
                else if (a.StartsWith("/DIR=", StringComparison.OrdinalIgnoreCase) || a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase))
                {
                    customDir = a.Substring(a.IndexOf('=') + 1).Trim('"');
                }
                else if (a.StartsWith("/LANG=", StringComparison.OrdinalIgnoreCase))
                {
                    string lc = a.Substring(6).Trim().ToLowerInvariant();
                    if (lc == "en" || lc == "pl" || lc == "ru" || lc == "zh")
                        lang = lc;
                }
                else if (a.Equals("/NO-SHORTCUTS", StringComparison.OrdinalIgnoreCase))
                {
                    noShortcuts = true;
                }
                else if (a.Equals("/NO-REGISTRY", StringComparison.OrdinalIgnoreCase))
                {
                    noRegistry = true;
                }
                else if (a.Equals("/NO-LAUNCH", StringComparison.OrdinalIgnoreCase))
                {
                    noLaunch = true;
                }
            }

            if (silent)
            {
                try
                {
                    InstallOptions opts = new InstallOptions
                    {
                        TargetDir = string.IsNullOrWhiteSpace(customDir) ? InstallerEngine.DefaultInstallDir() : customDir,
                        UiLang = lang,
                        ShortcutDesktop = !noShortcuts,
                        ShortcutStartMenu = !noShortcuts,
                        ShortcutSendTo = !noShortcuts,
                        RegisterUninstall = !noRegistry,
                        LaunchAfter = false
                    };
                    InstallerEngine.RunInstall(Assembly.GetExecutingAssembly().Location, opts, null);
                    if (!noLaunch)
                    {
                        // W trybie /S domyslnie nie uruchamiamy okna GUI, chyba ze jawnie podano inaczej
                    }
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }

            Application.Run(new HudSetupForm(lang, customDir));
            return 0;
        }
    }
}
