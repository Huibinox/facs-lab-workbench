# FACS Lab Workbench v7

Extract the package into a new folder and double-click `Start-Workbench.bat`. Requires Windows, Google Chrome, and Python 3.10+. Dependencies are listed in `app/Samples/requirements.txt`. Install missing dependencies with:

```powershell
py -3 -m pip install -r app/Samples/requirements.txt
```

The workbench brings together Sample Management, Lab Schedule, Assay File Library, and PDF Tools, with consistent titles, purple action buttons, grey-and-white backgrounds, dialogs, and keyboard focus styling. The decorative 96h icon has been removed. Lab Schedule places staff management and shared settings to the right of the title; 30-second synchronisation, drag-and-drop scheduling, and manual saving are unchanged.

The application interface remains unchanged. Chinese labels below identify existing controls and paths.

## Existing data

Sample Management and Assay File Library reuse the directory settings already saved on the computer. Lab Schedule also reuses a previously selected shared path. If an older version used the default Schedule directory, open Lab Schedule → Shared Settings (`共享设置`) after launching the new version. Browse to the old Schedule folder—the parent folder containing `data`—save, and restart.

Do not replace the actual schedule library with an empty directory. Selecting a folder does not move data. Keep the older version available if you need to return to it.

Each colleague launches the workbench from the shared drive on their own computer. Keep the local service window open while using it.

## PDF operations

1. Browse to folders, scan for PDFs, and select files.
2. Check Only: checks readability and the PDF header, not every page.
3. Sequential Preview Check: opens each file for manual review. Close it and click Continue; this mode does not print.
4. Sequential Check · Manual Close (default): open the current file → review it → click Start Printing → confirm that the job entered the queue → close the PDF manually → click Continue. This mode is recommended for large files.
5. Automatic Continuous: submits files one at a time without manual confirmation. The optional Close PDF After Queue Processing (Small Files) setting waits for the corresponding job to leave the queue, then sends Acrobat a close command for that file only. If closing fails, further processing stops.
6. Stop Further Processing: stops additional submissions; jobs already queued are not cancelled.

Printing requires Acrobat Reader's desktop interface and the Windows default physical printer. Open Acrobat Reader before using automatic continuous mode. Entering or leaving the queue does not confirm that physical printing has finished. In manual-close mode, the user confirms closure; the application does not detect whether the file was actually closed.

## Verification for this update

Edge rendering checks passed for all four pages, title layouts, settings/staff dialogs, and narrow windows without page overflow. Isolated PDF simulations checked manual confirmation gates, repeated-click protection, stopping, preview-only mode, continuous processing, and automatic per-file closing.

No real printer was used, and no real shared schedule or document library was read or changed. Company shared-drive behaviour and actual Acrobat printing/closing still require on-site verification.

## v5: Organise an older Assay library

Open Assay File Library → Organise Old Library (`整理旧库`):

1. Browse to the old folder. Subfolders are scanned recursively.
2. Select a destination outside the old folder. The application creates a separate timestamped Assay Library folder without overwriting existing libraries.
3. After scanning, review project numbers, names, and dates. Click Save Review (`保存核对`) after editing a row.
4. Click Confirm and Create New Library (`确认并建立新库`). When complete, click Use This New Library (`使用这个新库`). Keep the launcher command window open during creation.

Example structure:

```text
Assay Library <timestamp>/
  123456-123456-FSA/
    123456-123456-FSA_SA.docx
    123456-123456-FSA_SA_4 samples.docx
    123456-123456-FSA_SA_C0D1 Predose.docx
    123456-123456-FSA_Qualification.docx
    123456-123456-FSA_Qualification_QC Blood.docx
    123456-123456-FSA_Qualification_Analyst.docx
  projects/
  待分类/
  整理清单.json
```

- `projects/` contains application-managed records and historical snapshots and must be retained.
- `待分类/` holds unclassified files, non-Word originals, and files with name conflicts.
- `整理清单.json` records sources, classification evidence, file checksums, and results.

SA_SA is normalised to SA. Validation records use Qualification; analyst qualification uses Qualification_Analyst, and QC blood qualification uses Qualification_QC Blood. Additional notes are retained, and the Chinese sample-count label `4样本` becomes `4 samples`. Ambiguous classifications are not guessed; fill them in during preview. Methods with the same name in the same project do not overwrite each other; later conflicting files remain in the unclassified folder.

Expiry dates are read from explicit expiry labels in DOCX body text, headers/footers, and expiry-date table columns. Supported formats include YYYY-MM-DD, YYYY/MM/DD, YYYY.MM.DD, and Chinese year/month/day notation. If several candidate dates exist, the earliest is selected and all recognition evidence is retained for review.

This does not provide OCR for images or arbitrary formats, and file modification times are not treated as expiry dates. Legacy .doc files can be copied into the library, but dates require manual entry. Source read failures, changes after scanning, and copy-verification failures are recorded explicitly. The application does not switch libraries automatically if failures remain. Symbolic links and directory junctions are not traversed.

Isolated tests covered all example naming patterns, date sources, preservation of duplicate names, unchanged source bytes, the full scan/copy/web-connection workflow, invalid input, and source-change detection. No real company archive folder was processed.

Interface notes: the sample page is titled Sample Management; title-bar buttons have white backgrounds, and the schedule record-count message has been removed.

## v6: Assay method list

Method name, page count, update time, expiry date, expiry status, and printing have separate columns. Double-click a record or focus it and press Enter to open Word. The last-column button prints.

Days to expiry use the Shanghai calendar date. Expired records show days overdue; records expiring today have a separate message. Dates within 5 days are red, within 30 days yellow, and later dates green. Missing dates are marked for entry.

DOCX page counts come from the saved Pages property; actual pagination is determined by Word. Legacy .doc files and files without that property show the page count as unavailable. Refreshing the list rereads metadata when files change.

Printing asks for confirmation, checks the record version and file changes, copies the document to the local temporary directory, and requests printing through the Windows Word association. The page does not equate a submitted request with physical output.

Synthetic Word files were used in Edge to check four expiry states, page counts, double-click and Enter opening, print-button calls, identical print-copy bytes, and rejection of stale versions. System open/print actions were simulated; no real printer received jobs.

## v7: Connection status placement

The sample connection status is positioned to the right of the Expired tab. The Assay connection status is to the right of the project/Word-record heading. Both use the same pale-purple status style as Lab Schedule.

The full Assay path remains available in the status tooltip and shared settings. The visible double-click instruction has been removed; double-click and Enter opening still work. Placement, connection states, and narrow-window layouts were checked in Edge.

Before first using staff management in the GitHub version, set the local administrator password:

```powershell
py -3 app/Schedule/set_password.py
```

## Team Tasks

The last tab contains shared tasks. On first use, choose your local user name and a shared task folder in Shared Settings. Everyone selects the same folder.

Tasks can be assigned to laboratory staff or PIs. General tasks appear in everyone's My Tasks view. Tasks can be created, completed, and reopened, with the requester, completing user, and completion time retained. Synchronisation runs every 30 seconds.

Names identify recorded actions; everyone can view and complete tasks. The interface and conflict handling were checked using isolated local folders. Concurrent use on the company shared drive still requires on-site confirmation.

## v10.1: Chrome

The main launcher now uses a standalone Google Chrome window and requires Chrome to be installed locally. The landscape window layout and isolated browser profile are retained.


## v10.3 PDF Tools · SumatraPDF
PDF Tools 改用 folder-pdf-printer v1.0.0 的逐份 SumatraPDF 命令行打印流程。首次点打印设置，浏览选择已有 SumatraPDF.exe 并保存，每台电脑各自记住路径。选择 PDF 文件夹可点浏览，也可粘贴路径。支持指定打印机、份数、单双面、颜色、纸张、缩放、试运行、停止后续任务，日志位于本机 LOCALAPPDATA/FACS Lab Workbench。超时或失败后暂停后续打印，请先核对队列再决定是否重试。程序包不含 SumatraPDF。已做模拟测试，真实打印需现场确认。


## People personnel module (2026-11)

The Workbench now has a standalone **People** tab. `Schedule/admin/people.json` is the authoritative roster for Analyst and PI dropdowns used by Lab Schedule, Team Tasks, Inventory and Workload. Historical spellings are resolved through aliases, so a rename does not invalidate existing schedule records.

People intentionally contains personnel management only: English name, aliases, Analyst/PI roles, active/disabled state and the fixed administrator (`Guibin Huang`). It does not include analyst qualification records, matrices, baselines, fields or endpoints.

All shared JSON modules use `shared_storage.py` for locking, cached reads and atomic writes. See `安装说明_People人员模块.md` in the delivery package for migration and installation steps.
