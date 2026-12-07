"""KAREL Compiler Studio — Windows desktop frontend for FANUC KTRANS.
Python 3 + Tkinter only. FANUC ROBOGUIDE/WinOLPC must be installed separately.
This tool compiles locally; it never uploads or runs robot programs.
"""
import os
import json
import shutil
import subprocess
import threading
import queue
import time
import locale
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

SETTINGS = Path(os.environ.get('APPDATA') or Path.home()) / 'KarelCompilerStudio' / 'settings.json'


def load_settings():
    try:
        data = json.loads(SETTINGS.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(SETTINGS)


def detect_compiler():
    found = shutil.which('ktrans.exe') or shutil.which('ktrans')
    if found:
        return found
    for root in [os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'), r'C:\Program Files (x86)', r'C:\Program Files']:
        if root:
            for relative in ['FANUC/WinOLPC/bin/ktrans.exe', 'FANUC/ROBOGUIDE/bin/ktrans.exe', 'FANUC/WinOLPC+/bin/ktrans.exe']:
                p = Path(root) / relative
                if p.is_file():
                    return str(p)
    return ''


def make_command(exe, version='', source=None, config=''):
    cmd = [str(exe)]
    if source is not None:
        if version.strip():
            cmd += ['/ver', version.strip()]
        if config.strip():
            cmd += ['/config', config.strip()]
        cmd += [Path(source).name]
    return cmd


def snapshot(folder):
    result = {}
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() == '.pc':
            try:
                s = p.stat()
                result[p] = (s.st_mtime_ns, s.st_ctime_ns, s.st_size)
            except OSError:
                pass
    return result


def decode_output(data):
    for encoding in ['utf-8', 'oem' if os.name == 'nt' else locale.getpreferredencoding(False), 'cp1252']:
        try:
            return data.decode(encoding)
        except (UnicodeError, LookupError):
            pass
    return data.decode('utf-8', errors='replace')


def invoke(cmd, cwd, cancel, timeout=180):
    options = {'cwd': str(cwd), 'stdout': subprocess.PIPE, 'stderr': subprocess.STDOUT, 'stdin': subprocess.DEVNULL, 'shell': False}
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, **options)
    start = time.monotonic()
    while True:
        try:
            data, _ = proc.communicate(timeout=0.25)
            return proc.returncode, decode_output(data), ''
        except subprocess.TimeoutExpired:
            reason = 'Cancelled' if cancel.is_set() else ('Timed out' if time.monotonic() - start > timeout else '')
            if reason:
                proc.kill()
                data, _ = proc.communicate()
                return proc.returncode, decode_output(data), reason


def compile_source(exe, source, version, config, cancel):
    source = Path(source).resolve()
    before = snapshot(source.parent)
    cmd = make_command(exe, version, source, config)
    rc, output, reason = invoke(cmd, source.parent, cancel)
    after = snapshot(source.parent)
    changed = [p for p, stat in after.items() if before.get(p) != stat and stat[2] > 0]
    expected = [p for p in changed if p.stem.lower() == source.stem.lower()]
    # KTRANS may return zero despite translation errors; require a fresh artifact.
    positive = 'translation successful' in output.lower()
    negative = any(s in output.lower() for s in ('translation failed', 'translation aborted', 'translation unsuccessful', 'no p-code generated'))
    if reason:
        status = reason.upper()
    elif rc != 0 or negative:
        status = 'FAILED'
    elif expected or (positive and changed):
        status = 'SUCCESS'
    else:
        status = 'UNVERIFIED'
    return status, rc, output, changed, reason


class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.paths = {}
        self.root.title('KAREL Compiler Studio | FANUC KTRANS')
        # Clamp the old saved geometry to the available display. Ignore old
        # position coordinates so the window cannot reopen off-screen.
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        max_w = max(320, screen_w - 32)
        max_h = max(280, screen_h - 100)
        saved = self.settings.get('compact_geometry', '850x560')
        import re
        match = re.match(r'^(\d+)x(\d+)', str(saved))
        w, h = (int(match[1]), int(match[2])) if match else (850, 560)
        min_w, min_h = min(650, max_w), min(480, max_h)
        w = min(max(w, min_w), max_w)
        h = min(max(h, min_h), max_h)
        self.root.minsize(min_w, min_h)
        self.root.geometry(f'{w}x{h}+{max(0,(screen_w-w)//2)}+{max(0,(screen_h-h-70)//2)}')
        self.exe = tk.StringVar(value=self.settings.get('exe') or detect_compiler())
        self.folder = tk.StringVar(value=self.settings.get('folder') or str(Path(__file__).resolve().parent))
        self.version = tk.StringVar(value=self.settings.get('version', 'V8.30-1'))
        self.config = tk.StringVar(value=self.settings.get('config', ''))
        self.status = tk.StringVar(value='Ready — choose a folder and select KAREL files.')
        self.build_ui()
        self.refresh(self.settings.get('selected', []))
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(100, self.poll)

    def build_ui(self):
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='KAREL Compiler Studio', font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 3))

        # Reserve space for the main actions BEFORE packing any expanding panels.
        actions = ttk.Frame(outer)
        actions.pack(fill='x', pady=(0, 5))
        self.compile_button = ttk.Button(actions, text='Compile selected', command=lambda: self.start(False))
        self.compile_button.pack(side='left', padx=(0, 4))
        self.all_button = ttk.Button(actions, text='Compile all', command=lambda: self.start(True))
        self.all_button.pack(side='left', padx=(0, 4))
        self.stop_button = ttk.Button(actions, text='Cancel build', command=self.cancel.set, state='disabled')
        self.stop_button.pack(side='left', padx=(0, 4))
        ttk.Button(actions, text='Save log…', command=self.save_log).pack(side='right')
        ttk.Button(actions, text='Clear log', command=self.clear_log).pack(side='right', padx=4)
        self.controls = [self.compile_button, self.all_button]

        setup = ttk.LabelFrame(outer, text='Compiler configuration', padding=5)
        setup.pack(fill='x')
        setup.columnconfigure(1, weight=1)
        for row, label, var, button, action in [
            (0, 'KTRANS executable', self.exe, 'Browse…', self.browse_exe),
            (1, 'Source folder', self.folder, 'Choose folder…', self.browse_folder),
            (2, 'Target version', self.version, 'Versions / help', self.help),
            (3, 'robot.ini (optional)', self.config, 'Browse…', self.browse_config)]:
            ttk.Label(setup, text=label).grid(row=row, column=0, sticky='w', padx=(0,6), pady=1)
            entry = ttk.Entry(setup, textvariable=var, width=20)
            entry.grid(row=row, column=1, sticky='ew', pady=1)
            b = ttk.Button(setup, text=button, command=action)
            b.grid(row=row, column=2, sticky='ew', padx=(5,0), pady=1)
            self.controls.extend([entry, b])

        tools = ttk.Frame(outer)
        tools.pack(fill='x', pady=(5,3))
        for text, action in [('Refresh', self.refresh), ('Add .KL files…', self.add_files), ('Select all', self.select_all), ('Clear selection', self.clear_selection), ('Open folder', self.open_folder)]:
            b = ttk.Button(tools, text=text, command=action)
            b.pack(side='left', padx=(0,3)); self.controls.append(b)

        # Fixed status bar, then the two resizable panels take remaining space.
        status = ttk.Label(outer, textvariable=self.status, anchor='w')
        status.pack(side='bottom', fill='x', pady=(4,0))
        pane = ttk.Panedwindow(outer, orient='vertical')
        pane.pack(fill='both', expand=True)
        filebox = ttk.LabelFrame(pane, text='KAREL files (Ctrl / Shift to select multiple)', padding=3)
        pane.add(filebox, weight=1)
        self.tree = ttk.Treeview(filebox, columns=('file','state','output'), show='headings', selectmode='extended', height=4)
        for name, title, width, minimum in [('file','Source file',270,100), ('state','Build status',110,85), ('output','Generated file(s)',220,90)]:
            self.tree.heading(name,text=title)
            self.tree.column(name,width=width,minwidth=minimum,stretch=name!='state')
        scroll = ttk.Scrollbar(filebox, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y'); self.tree.pack(fill='both',expand=True)
        self.tree.tag_configure('SUCCESS', foreground='#08783d')
        self.tree.tag_configure('FAILED', foreground='#b42318')
        self.tree.tag_configure('UNVERIFIED', foreground='#946200')
        logbox = ttk.LabelFrame(pane, text='Compiler output / errors', padding=3)
        pane.add(logbox, weight=2)
        self.log = ScrolledText(logbox, height=4, width=40, wrap='word', font=('Consolas', 9), state='disabled')
        self.log.pack(fill='both',expand=True)
        self.log.tag_configure('ok',foreground='#08783d')
        self.log.tag_configure('bad',foreground='#b42318')
        self.log.tag_configure('warn',foreground='#946200')

    def persist(self):
        try:
            save_settings({'exe':self.exe.get(),'folder':self.folder.get(),'version':self.version.get(),'config':self.config.get(),'geometry':self.root.geometry(),'compact_geometry':self.root.geometry(),'selected':[str(self.paths[i]) for i in self.tree.selection() if i in self.paths]})
        except OSError as e:
            self.append(f'Could not save settings: {e}\n','warn')

    def browse_exe(self):
        path = filedialog.askopenfilename(title='Locate FANUC ktrans.exe',filetypes=[('Executable','*.exe'),('All files','*')])
        if path: self.exe.set(path); self.persist()

    def browse_folder(self):
        path = filedialog.askdirectory(initialdir=self.folder.get() if Path(self.folder.get()).is_dir() else str(Path.home()))
        if path: self.folder.set(path); self.refresh([]); self.persist()

    def browse_config(self):
        path = filedialog.askopenfilename(title='Optional FANUC robot configuration',filetypes=[('INI files','*.ini'),('All files','*')])
        if path: self.config.set(path); self.persist()

    def refresh(self, selected=None):
        if self.busy: return
        if selected is None: selected = [str(self.paths[i]) for i in self.tree.selection() if i in self.paths]
        folder = Path(self.folder.get()).expanduser()
        self.tree.delete(*self.tree.get_children()); self.paths.clear()
        if not folder.is_dir(): self.status.set('Source folder does not exist.'); return
        try:
            files = sorted((p.resolve() for p in folder.iterdir() if p.is_file() and p.suffix.lower()=='.kl'),key=lambda p:p.name.lower())
            for p in files:
                i = self.add_path(p)
                if str(p) in selected: self.tree.selection_add(i)
            self.status.set(f'{len(files)} KAREL file(s) found. Select files or use Compile all.')
        except OSError as e: self.status.set(str(e))

    def add_path(self,p):
        for i, existing in self.paths.items():
            if existing == p: return i
        label = p.name if p.parent == Path(self.folder.get()).resolve() else str(p)
        i = self.tree.insert('', 'end', values=(label,'Ready','—'))
        self.paths[i] = p
        return i

    def add_files(self):
        names = filedialog.askopenfilenames(initialdir=self.folder.get(),filetypes=[('KAREL source','*.kl *.KL'),('All files','*')])
        for name in names:
            p = Path(name).resolve()
            if p.suffix.lower()=='.kl': self.tree.selection_add(self.add_path(p))
        self.persist()

    def select_all(self): self.tree.selection_set(self.tree.get_children()); self.persist()
    def clear_selection(self): self.tree.selection_remove(self.tree.selection()); self.persist()

    def open_folder(self):
        try:
            if os.name=='nt': os.startfile(str(Path(self.folder.get()).resolve()))
            else: subprocess.Popen(['xdg-open',str(Path(self.folder.get()).resolve())])
        except OSError as e: messagebox.showerror('Folder',str(e))

    def append(self,text,tag=''):
        self.log.configure(state='normal'); self.log.insert('end',text,tag); self.log.see('end'); self.log.configure(state='disabled')

    def clear_log(self):
        self.log.configure(state='normal'); self.log.delete('1.0','end'); self.log.configure(state='disabled')

    def save_log(self):
        name = filedialog.asksaveasfilename(defaultextension='.txt',filetypes=[('Text file','*.txt')],initialfile='karel_build_log.txt')
        if name:
            try: Path(name).write_text(self.log.get('1.0','end-1c'),encoding='utf-8')
            except OSError as e: messagebox.showerror('Save log',str(e))

    def executable(self):
        raw = os.path.expandvars(self.exe.get().strip().strip('"'))
        found = shutil.which(raw) if raw else None
        if not found and raw and Path(raw).is_file(): found = raw
        if not found:
            messagebox.showerror('KTRANS not found','Select your installed FANUC ktrans.exe.\nTypical location:\nC:\\Program Files (x86)\\FANUC\\WinOLPC\\bin\\ktrans.exe')
            return None
        return Path(found).resolve()

    def set_busy(self, flag):
        self.busy = flag
        for w in self.controls: w.configure(state='disabled' if flag else 'normal')
        self.stop_button.configure(state='normal' if flag else 'disabled')
        if flag: self.cancel.clear()

    def help(self):
        exe = self.executable()
        if not exe: return
        self.persist(); self.set_busy(True); self.status.set('Requesting KTRANS help / supported versions…')
        def worker():
            try:
                rc,out,reason=invoke([str(exe)],exe.parent,self.cancel,timeout=30)
                self.events.put(('log',f'\nKTRANS help (exit {rc}) {reason}\n{out}\n',''))
            except Exception as e: self.events.put(('log',f'{e}\n','bad'))
            finally: self.events.put(('done','Help finished. Check the compiler output.'))
        threading.Thread(target=worker,daemon=True).start()

    def start(self, all_files):
        if self.busy: return
        exe=self.executable()
        if not exe: return
        ids=self.tree.get_children() if all_files else self.tree.selection()
        if not ids: messagebox.showinfo('Select files','Select one or more .KL files first.'); return
        version=self.version.get().strip(); config=self.config.get().strip().strip('"')
        if config:
            p=Path(os.path.expandvars(config)).expanduser().resolve()
            if not p.is_file(): messagebox.showerror('Configuration','robot.ini file not found.'); return
            config=str(p)
        jobs=[(i,self.paths[i]) for i in ids]
        if not messagebox.askokcancel('Compile locally',f'Compile {len(jobs)} file(s) for {version or "compiler default"}?\nExisting .PC files may be overwritten by KTRANS.\nNo files will be uploaded to a robot.'):
            return
        self.persist(); self.set_busy(True)
        for i,p in jobs: self.tree.set(i,'state','Queued'); self.tree.set(i,'output','—'); self.tree.item(i,tags=())
        def worker():
            counts={}
            try:
                for i,p in jobs:
                    if self.cancel.is_set(): self.events.put(('row',i,'SKIPPED','—')); continue
                    self.events.put(('row',i,'Compiling','—'))
                    self.events.put(('log','\n'+'='*65+'\n'+str(p)+'\n> '+subprocess.list2cmdline(make_command(exe,version,p,config))+'\n',''))
                    try:
                        state,rc,out,files,reason=compile_source(exe,p,version,config,self.cancel)
                        self.events.put(('log',out+'\n',''))
                        msg=f'{state} | exit code {rc}'
                        if files: msg+=' | changed output: '+', '.join(str(f) for f in files)
                        if state=='UNVERIFIED': msg+=' | No fresh confirmed .PC file. Existing output may be stale.'
                        if state!='SUCCESS' and files: msg+=' | Do not use partial/unverified output.'
                    except Exception as e:
                        state='FAILED'; files=[]; msg=str(e)
                    counts[state]=counts.get(state,0)+1
                    self.events.put(('row',i,state,', '.join(f.name for f in files) or '—'))
                    self.events.put(('log',msg+'\n','ok' if state=='SUCCESS' else 'warn' if state=='UNVERIFIED' else 'bad'))
            finally:
                summary='Build finished: '+', '.join(f'{n} {s.lower()}' for s,n in counts.items()) if counts else 'Build cancelled.'
                if self.cancel.is_set(): summary+=' Cancel requested; remaining files skipped.'
                self.events.put(('done',summary))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        try:
            while True:
                event=self.events.get_nowait(); kind=event[0]
                if kind=='log': self.append(event[1],event[2])
                elif kind=='row':
                    _,i,state,output=event
                    if self.tree.exists(i): self.tree.set(i,'state',state); self.tree.set(i,'output',output); self.tree.item(i,tags=(state,))
                    if state=='Compiling': self.status.set('Compiling '+self.paths[i].name+'…')
                elif kind=='done': self.set_busy(False); self.status.set(event[1]); self.append('\n'+event[1]+'\n'); self.persist()
        except queue.Empty: pass
        self.root.after(100,self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo('Build running','Cancel the build or wait until it finishes before closing.'); return
        self.persist(); self.root.destroy()


if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
