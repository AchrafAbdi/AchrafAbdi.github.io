"""KAREL PDF Studio: persistent desktop GUI, direct source reading, custom colours.
Requires Python with Tkinter and ReportLab (4.4.4 is sufficient).
No VS Code clipboard, network access, or other packages required.
"""
from pathlib import Path
import os
import re
import json
import sys
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox, font as tkfont
from functools import lru_cache

try:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
except ImportError:
    raise SystemExit('Install ReportLab: python -m pip install "reportlab==4.4.4" "pillow<13"')

# Print-friendly approximation of the preceding VS Code screenshot, not a theme importer.
PALETTE = {
    'plain': ('Other identifiers / text', '#242424'),
    'keyword': ('Program keywords', '#265DA3'),
    'control': ('Control flow (IF, WHILE, CASE)', '#BD2026'),
    'type': ('Data types', '#8A4B18'),
    'variable': ('Variables / parameters', '#005A9C'),
    'routine': ('Program / routine names', '#956600'),
    'builtin': ('Built-in routines', '#C04A0B'),
    'constant': ('Constants (PG_*, TRUE, CR)', '#777020'),
    'system': ('System variables ($...)', '#7F3694'),
    'directive': ('Compiler directives', '#41677A'),
    'environment': ('Environment groups', '#777020'),
    'comment': ('Comments', '#596B64'),
    'string': ('Strings', '#54721C'),
    'number': ('Numbers', '#777020'),
    'operator': ('Operators / punctuation', '#404040'),
    'guide': ('Indentation guides', '#A0A0A0'),
    'line_number': ('Line numbers', '#707070'),
    'header': ('Page header / footer', '#303030'),
    'background': ('Page background', '#FFFFFF'),
}
DEFAULT_COLORS = {k: v[1] for k, v in PALETTE.items()}
CONFIG_PATH = Path(os.environ.get('APPDATA') or Path.home() / '.config') / 'KarelPdfStudio' / 'settings.json'
DEFAULTS = dict(source=str(Path(__file__).resolve().parent), output='', indent=2, tab_size=4,
                font_size=9, spacing=1.48, orientation='Portrait', guides=True,
                line_numbers=True, overwrite=False, all_files=True, selected=[],
                preview='', geometry='', colors=DEFAULT_COLORS)
HEX = re.compile(r'^#[0-9A-Fa-f]{6}$')

KEYWORDS = set('PROGRAM ROUTINE BEGIN END VAR CONST TYPE FROM RETURN USING ENDUSING BYNAME IN OUT AS WITH IMPORT EXPORT'.split())
CONTROL = set('IF THEN ELSE ENDIF SELECT OF CASE ENDSELECT WHILE DO ENDWHILE REPEAT UNTIL FOR TO DOWNTO ENDFOR LOOP ENDLOOP GOTO LABEL AND OR NOT DIV MOD WHEN CONDITION ENDCONDITION ENABLE DISABLE PURGE'.split())
TYPES = set('INTEGER REAL BOOLEAN STRING ARRAY STRUCTURE ENDSTRUCTURE FILE POSITION XYZWPR XYZWPREXT JOINTPOS VECTOR CONFIG PATH SHORT BYTE UNINIT'.split())
BUILTINS = set('WRITE READ OPEN CLOSE OPEN_FILE CLOSE_FILE IO_STATUS GET_TSK_INFO SET_TSK_ATTR RUN_TASK ABORT_TASK PAUSE_TASK CONT_TASK CALL_PROG DELAY GET_VAR SET_VAR GET_FILE_INFO DELETE_FILE COPY_FILE GET_FLAG SET_FLAG GET_REG SET_INT_REG GET_POS_REG SET_POS_REG STR_LEN SUB_STR CNV_STR_INT CNV_INT_STR INDEX GET_TIME SET_TIME CNV_TIME_STR MSG_CONNECT MSG_DISCO MSG_PING MSG_READ MSG_WRITE GET_PORT_ASG SET_PORT_ASG GET_ATTR_PRG SET_FILE_ATR GET_FILE_POS SET_FILE_POS SET_INT_REG GET_REG GET_POS_TPE GET_JPOS_TPE GET_TPE_PRM GET_POS_REG SET_POS_REG GET_JPOS_REG SET_JPOS_REG GET_TSK_ATTR ABORT GET_COMMENT SET_COMMENT GET_PORT_MOD SET_PORT_MOD GET_PORT_CMT SET_PORT_CMT SEMAPHORE PEND_SEMA POST_SEMA BYTES_AHEAD FILE_LIST RENAME_FILE CLR_IO_STAT GET_USEC_TIM CNV_REAL_STR CNV_STR_REAL ROUND TRUNC ABS SQRT SIN COS ATAN2 UNINIT'.split())
CONSTANTS = set('TRUE FALSE CR LF NULL MAXINT MININT'.split())
ENVIRONMENTS = set('PBCORE MULTI FDEV SYSTEM REGOPE UIF KCLOP MOTION STRNG IOSET MEMOPE PBCORE PBCORE2'.split())
TOKEN_RE = re.compile(r"--[^\n]*|'(?:''|[^'])*(?:'|$)|\"(?:\"\"|[^\"])*(?:\"|$)|%[A-Za-z_]\w*|\$[A-Za-z_][\w$]*|\b\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?\b|[A-Za-z_]\w*|[^\w\s]", re.UNICODE)
DECL_RE = re.compile(r'(?:^|[;(])\s*(?:VAR\s+)?([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*:\s*[A-Za-z_]', re.I | re.M)
SAMPLE = """PROGRAM F_DELETE
%NOLOCKGROUP
%ENVIRONMENT FDEV
%ENVIRONMENT PBCORE

CONST
  MAX_ATTEMPTS = 5

ROUTINE file_delete(datei_name : STRING)
VAR
  loesch_status : INTEGER
  task_status : INTEGER
BEGIN
  -- Datei loeschen
  DELETE_FILE(datei_name, FALSE, loesch_status)
  IF loesch_status = 0 THEN
    WRITE('Datei geloescht: ', datei_name, CR)
  ELSE
    WRITE('Loeschfehler: ', loesch_status, CR)
  ENDIF
  IF task_status = PG_RUNNING THEN
    WRITE('RUNNING', CR)
  ENDIF
END file_delete

BEGIN
  file_delete('FLAG.DT')
END F_DELETE"""


def load_settings(path=CONFIG_PATH):
    result = dict(DEFAULTS, colors=dict(DEFAULT_COLORS), selected=[])
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict): return result
    except (OSError, ValueError):
        return result
    for k in ('source', 'output', 'preview', 'geometry'):
        if isinstance(data.get(k), str): result[k] = data[k]
    for k in ('guides', 'line_numbers', 'overwrite', 'all_files'):
        if isinstance(data.get(k), bool): result[k] = data[k]
    for k, low, high in [('indent',1,16), ('tab_size',1,16), ('font_size',6,16), ('spacing',1.0,2.4)]:
        v = data.get(k)
        if type(v) in (int,float) and low <= v <= high:
            result[k] = int(v) if k in ('indent','tab_size') else float(v)
    if data.get('orientation') in ('Portrait','Landscape'): result['orientation'] = data['orientation']
    if isinstance(data.get('selected'),list): result['selected'] = [x for x in data['selected'] if isinstance(x,str)]
    if isinstance(data.get('colors'),dict):
        result['colors'].update({k:v.upper() for k,v in data['colors'].items() if k in PALETTE and isinstance(v,str) and HEX.fullmatch(v)})
    return result


def save_settings(settings, path=CONFIG_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(settings, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def read_source(path):
    raw = Path(path).read_bytes()
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')): return raw.decode('utf-16')
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try: return raw.decode(enc)
        except UnicodeDecodeError: pass
    return raw.decode('latin-1')


def symbol_table(lines):
    code = '\n'.join(lines)
    # Strip comments and strings without treating their contents as declarations.
    code = re.sub(r"--[^\n]*|'(?:''|[^'\n])*'|\"(?:\"\"|[^\"\n])*\"", lambda m: ' '*len(m.group()), code)
    variables = {name.strip().upper() for m in DECL_RE.finditer(code) for name in m[1].split(',')}
    routines = {m.upper() for m in re.findall(r'(?im)^\s*(?:PROGRAM|ROUTINE)\s+([A-Za-z_]\w*)',code)}
    constants = set(CONSTANTS)
    section = False
    for line in code.splitlines():
        stripped = line.strip()
        if re.match(r'^CONST\b',stripped,re.I):
            section = True
            stripped = re.sub(r'^CONST\s*','',stripped,flags=re.I)
        elif re.match(r'^(VAR|TYPE|BEGIN|ROUTINE|PROGRAM|END)\b',stripped,re.I): section = False
        if section:
            m = re.match(r'([A-Za-z_]\w*)\s*=',stripped)
            if m: constants.add(m[1].upper())
    return variables, routines, constants


def syntax_spans(line, symbols):
    variables, routines, constants = symbols
    spans = []
    pos = 0
    environment_line = bool(re.match(r'^\s*%ENVIRONMENT\b',line,re.I))
    for m in TOKEN_RE.finditer(line):
        a,b = m.span(); t=m[0]; u=t.upper()
        if a > pos: spans.append((pos,a,'plain'))
        if t.startswith('--'): kind='comment'
        elif t.startswith(("'",'"')): kind='string'
        elif t.startswith('%'): kind='directive'
        elif t.startswith('$'): kind='system'
        elif t[0].isdigit(): kind='number'
        elif u in CONTROL: kind='control'
        elif u in KEYWORDS: kind='keyword'
        elif u in TYPES: kind='type'
        elif environment_line and re.match(r'^[A-Za-z_]',t): kind='environment'
        elif u in constants or u.startswith(('PG_','TSK_')): kind='constant'
        elif u in variables: kind='variable'
        elif u in routines: kind='routine'
        elif u in BUILTINS: kind='builtin'
        elif re.match(r'^[A-Za-z_]\w*$',t) and re.match(r'\s*\(',line[b:]): kind='routine'
        elif re.match(r'[^\w\s]',t): kind='operator'
        else: kind='plain'
        spans.append((a,b,kind)); pos=b
    if pos<len(line): spans.append((pos,len(line),'plain'))
    return spans


def source_data(text, tab_size):
    lines=text.expandtabs(tab_size).splitlines() or ['']
    symbols=symbol_table(lines)
    levels=[len(x)-len(x.lstrip(' ')) for x in lines]
    before=[]; prev=0
    for line,level in zip(lines,levels):
        before.append(prev)
        if line.strip(): prev=level
    nxt=0
    for i in range(len(lines)-1,-1,-1):
        if lines[i].strip(): nxt=levels[i]
        else: levels[i]=min(before[i],nxt)
    return lines,levels,[syntax_spans(x,symbols) for x in lines]


@lru_cache(maxsize=1)
def choose_font():
    candidates=[Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/consola.ttf',Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'),Path('/System/Library/Fonts/Menlo.ttc')]
    for path in candidates:
        if path.is_file():
            try:
                pdfmetrics.registerFont(TTFont('CodeMono',str(path))); return 'CodeMono'
            except Exception: pass
    return 'Courier'


def target_pdf(path, folder, overwrite):
    target=folder/(path.stem+'.pdf')
    if overwrite: return target
    i=2
    while target.exists():
        target=folder/f'{path.stem}_{i}.pdf'; i+=1
    return target


def export_pdf(path, settings):
    path=Path(path)
    lines,levels,spans=source_data(read_source(path),settings['tab_size'])
    colors=settings['colors']; size=settings['font_size']; font=choose_font()
    page_size=landscape(A4) if settings['orientation']=='Landscape' else A4
    width,height=page_size; margin=39; top=height-79; bottom=54
    leading=size*settings['spacing']; cell=pdfmetrics.stringWidth('M',font,size)
    number_right=margin+max(3,len(str(len(lines))))*cell
    code_x=number_right+19 if settings['line_numbers'] else margin
    max_chars=int((width-margin-code_x)/cell)
    rows=[]
    for i,(line,level,parts) in enumerate(zip(lines,levels,spans),1):
        for start in range(0,max(1,len(line)),max_chars):
            stop=start+max_chars
            chunks=[(max(a,start)-start,line[max(a,start):min(b,stop)],kind) for a,b,kind in parts if b>start and a<stop]
            rows.append((i if start==0 else None,min(level,max_chars) if start==0 else 0,chunks))
    per_page=int((top-bottom)/leading)+1
    pages=(len(rows)+per_page-1)//per_page
    folder=Path(settings['output']) if settings['output'] else path.parent
    folder.mkdir(parents=True,exist_ok=True)
    target=target_pdf(path,folder,settings['overwrite'])
    tmp=target.with_suffix('.pdf.tmp')
    pdf=canvas.Canvas(str(tmp),pagesize=page_size); pdf.setTitle(path.name)
    def fill(k): pdf.setFillColor(HexColor(colors[k]))
    def stroke(k): pdf.setStrokeColor(HexColor(colors[k]))
    for page in range(pages):
        fill('background'); pdf.rect(0,0,width,height,stroke=0,fill=1)
        fill('header'); pdf.setFont('Helvetica-Bold',13); pdf.drawString(margin,height-39,path.name)
        pdf.setFont('Helvetica',8); pdf.drawString(margin,height-53,'KAREL source code')
        stroke('guide'); pdf.setLineWidth(.5); pdf.line(margin,height-61,width-margin,height-61)
        pdf.setFont(font,size)
        for k,(number,level,parts) in enumerate(rows[page*per_page:(page+1)*per_page]):
            y=top-k*leading
            if settings['guides']:
                stroke('guide'); pdf.setLineWidth(.45)
                for col in range(0,level,settings['indent']):
                    x=code_x+(col+.15)*cell; pdf.line(x,y-.35*leading,x,y+.65*leading)
            if number is not None and settings['line_numbers']:
                fill('line_number'); pdf.drawRightString(number_right,y,str(number))
            for offset,part,kind in parts:
                fill(kind); pdf.drawString(code_x+offset*cell,y,part)
        stroke('guide'); pdf.line(margin,40,width-margin,40)
        fill('header'); pdf.setFont('Helvetica',8); pdf.drawString(margin,27,path.name)
        pdf.drawRightString(width-margin,27,f'{page+1} / {pages}'); pdf.showPage()
    try:
        pdf.save(); tmp.replace(target)
    finally:
        if tmp.exists(): tmp.unlink()
    return target


class Studio:
    def __init__(self,root):
        self.root=root; self.settings=load_settings(); self.files=[]; self.preview_job=None; self.save_job=None; self.refreshing=False
        root.title('KAREL PDF Studio'); root.geometry(self.settings['geometry'] or '1160x780'); root.minsize(820,570)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.vars={}
        for k in ('source','output','indent','tab_size','font_size','spacing','orientation','guides','line_numbers','overwrite'):
            self.vars[k]=(tk.BooleanVar if isinstance(self.settings[k],bool) else tk.StringVar)(value=self.settings[k])
        self.color_vars={k:tk.StringVar(value=v) for k,v in self.settings['colors'].items()}
        self.preview_var=tk.StringVar(value='Example')
        self.status=tk.StringVar(value='Ready')
        self.build()
        for k,v in self.vars.items(): v.trace_add('write',lambda *_: self.changed())
        for k,v in self.color_vars.items(): v.trace_add('write',lambda *_,k=k: self.color_changed(k))
        self.preview_var.trace_add('write',lambda *_: self.changed())
        self.refresh(initial=True)
        if self.preview_job: self.root.after_cancel(self.preview_job)
        self.render_preview()

    def build(self):
        r=self.root
        top=ttk.Frame(r,padding=(16,12)); top.pack(fill='x')
        ttk.Label(top,text='KAREL PDF Studio',font=('Segoe UI',20,'bold')).pack(side='left')
        ttk.Label(top,text='Automatic source-to-PDF export',foreground='#606870').pack(side='right')
        paned=ttk.Panedwindow(r,orient='horizontal'); paned.pack(fill='both',expand=True,padx=12,pady=(0,8))
        left=ttk.Frame(paned,padding=6); right=ttk.Frame(paned,padding=6); paned.add(left,weight=2); paned.add(right,weight=3)
        paths=ttk.LabelFrame(left,text='Source & output',padding=8); paths.pack(fill='x')
        for row,k,label in [(0,'source','KAREL folder'),(1,'output','PDF folder (blank = source folder)')]:
            ttk.Label(paths,text=label).grid(row=row*2,column=0,columnspan=3,sticky='w')
            e=ttk.Entry(paths,textvariable=self.vars[k]); e.grid(row=row*2+1,column=0,sticky='ew',pady=(2,6)); e.bind('<Return>',lambda e:self.refresh())
            ttk.Button(paths,text='Browse…',command=lambda k=k:self.browse(k)).grid(row=row*2+1,column=1,padx=(5,0),pady=(0,4))
            if k=='output': ttk.Button(paths,text='Clear',width=5,command=lambda:self.vars['output'].set('')).grid(row=row*2+1,column=2,padx=(3,0))
        paths.columnconfigure(0,weight=1)
        fl=ttk.LabelFrame(left,text='KAREL files (all selected by default)',padding=6); fl.pack(fill='x',pady=7)
        wrap=ttk.Frame(fl); wrap.pack(fill='x'); self.listbox=tk.Listbox(wrap,height=5,selectmode='extended',exportselection=False,font=('Consolas',10)); self.listbox.pack(side='left',fill='both',expand=True)
        sc=ttk.Scrollbar(wrap,command=self.listbox.yview); sc.pack(side='right',fill='y'); self.listbox.configure(yscrollcommand=sc.set)
        self.listbox.bind('<<ListboxSelect>>',self.selection_changed)
        bar=ttk.Frame(fl); bar.pack(fill='x',pady=(5,0))
        ttk.Button(bar,text='Select all',command=self.select_all).pack(side='left'); ttk.Button(bar,text='None',command=self.select_none).pack(side='left',padx=4); ttk.Button(bar,text='Refresh files',command=self.refresh).pack(side='right')
        tabs=ttk.Notebook(left); tabs.pack(fill='both',expand=True)
        palette_tab=ttk.Frame(tabs,padding=4); layout_tab=ttk.Frame(tabs,padding=12); tabs.add(palette_tab,text='Colours'); tabs.add(layout_tab,text='PDF layout')
        pc=tk.Canvas(palette_tab,highlightthickness=0,height=230); pc.pack(side='left',fill='both',expand=True); ps=ttk.Scrollbar(palette_tab,orient='vertical',command=pc.yview); ps.pack(side='right',fill='y'); pc.configure(yscrollcommand=ps.set)
        pf=ttk.Frame(pc,padding=3); win=pc.create_window((0,0),window=pf,anchor='nw'); pf.bind('<Configure>',lambda e:pc.configure(scrollregion=pc.bbox('all'))); pc.bind('<Configure>',lambda e:pc.itemconfigure(win,width=e.width))
        def wheel(e): pc.yview_scroll(-int(e.delta/120) if e.delta else 0,'units')
        pc.bind('<MouseWheel>',wheel); pf.bind('<MouseWheel>',wheel)
        self.swatches={}
        for i,(k,(label,_)) in enumerate(PALETTE.items()):
            ttk.Label(pf,text=label).grid(row=i,column=0,sticky='w',pady=2)
            b=tk.Button(pf,width=3,bg=self.color_vars[k].get(),activebackground=self.color_vars[k].get(),command=lambda k=k:self.pick_color(k),relief='solid',bd=1); b.grid(row=i,column=1,padx=5); self.swatches[k]=b
            e=ttk.Entry(pf,textvariable=self.color_vars[k],width=9); e.grid(row=i,column=2,sticky='e'); e.bind('<FocusOut>',lambda ev,k=k:self.validate_color(k)); e.bind('<Return>',lambda ev,k=k:self.validate_color(k))
        pf.columnconfigure(0,weight=1)
        ttk.Button(pf,text='Reset all colours to defaults',command=self.reset_colors).grid(row=len(PALETTE),column=0,columnspan=3,sticky='ew',pady=8)
        for i,(k,label,low,high,inc) in enumerate([('indent','Spaces per indentation level',1,16,1),('tab_size','Tab width',1,16,1),('font_size','PDF font size (pt)',6,16,.5),('spacing','Line spacing',1,2.4,.1)]):
            ttk.Label(layout_tab,text=label).grid(row=i,column=0,sticky='w',pady=5); ttk.Spinbox(layout_tab,from_=low,to=high,increment=inc,textvariable=self.vars[k],width=8).grid(row=i,column=1,sticky='e')
        ttk.Label(layout_tab,text='A4 orientation').grid(row=4,column=0,sticky='w',pady=5); ttk.Combobox(layout_tab,textvariable=self.vars['orientation'],values=['Portrait','Landscape'],state='readonly',width=11).grid(row=4,column=1,sticky='e')
        for i,(k,label) in enumerate([('guides','Show vertical indentation guides'),('line_numbers','Show line numbers'),('overwrite','Overwrite existing PDFs (otherwise numbered copies)')],5):
            ttk.Checkbutton(layout_tab,text=label,variable=self.vars[k]).grid(row=i,column=0,columnspan=2,sticky='w',pady=5)
        layout_tab.columnconfigure(0,weight=1)
        pbar=ttk.Frame(right); pbar.pack(fill='x',pady=(0,5)); ttk.Label(pbar,text='Live code preview',font=('Segoe UI',12,'bold')).pack(side='left'); self.preview_combo=ttk.Combobox(pbar,textvariable=self.preview_var,state='readonly',width=24); self.preview_combo.pack(side='right')
        holder=ttk.Frame(right); holder.pack(fill='both',expand=True); holder.rowconfigure(0,weight=1); holder.columnconfigure(0,weight=1)
        self.preview=tk.Canvas(holder,bg='#FFFFFF',highlightthickness=1,highlightbackground='#CCCCCC'); self.preview.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(holder,command=self.preview.yview); sy.grid(row=0,column=1,sticky='ns'); sx=ttk.Scrollbar(holder,orient='horizontal',command=self.preview.xview); sx.grid(row=1,column=0,sticky='ew'); self.preview.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        self.preview.bind('<MouseWheel>',lambda e:self.preview.yview_scroll(-int(e.delta/120),'units'))
        ttk.Label(right,text='Preview uses the same syntax rules and colours as PDF export. Page wrapping may differ.',wraplength=460).pack(anchor='w',pady=5)
        bottom=ttk.Frame(r,padding=(14,4,14,12)); bottom.pack(fill='x'); ttk.Label(bottom,textvariable=self.status,wraplength=660).pack(side='left',fill='x',expand=True)
        ttk.Button(bottom,text='Open PDF folder',command=self.open_output).pack(side='right',padx=5); self.export_button=ttk.Button(bottom,text='Export selected to PDF',command=self.export_selected); self.export_button.pack(side='right')

    def collect(self):
        s=dict(self.settings)
        for k,v in self.vars.items():
            if k in ('indent','tab_size','font_size','spacing'):
                try:
                    val=float(v.get()); low,high={'indent':(1,16),'tab_size':(1,16),'font_size':(6,16),'spacing':(1,2.4)}[k]
                    if low<=val<=high: s[k]=int(val) if k in ('indent','tab_size') else val
                except (ValueError,TypeError): pass
            else: s[k]=v.get()
        s['colors']=dict(self.settings['colors'])
        for k,v in self.color_vars.items():
            if HEX.fullmatch(v.get()): s['colors'][k]=v.get().upper()
        s['selected']=[self.files[i].name for i in self.listbox.curselection() if i<len(self.files)]
        s['all_files']=len(s['selected'])==len(self.files)
        s['preview']=self.preview_var.get(); s['geometry']=self.root.geometry()
        return s

    def save(self):
        if self.save_job: self.root.after_cancel(self.save_job)
        self.save_job=None; self.settings=self.collect()
        try: save_settings(self.settings)
        except OSError as e: self.status.set(f'Could not save settings: {e}')

    def changed(self):
        if self.refreshing: return
        if self.preview_job: self.root.after_cancel(self.preview_job)
        self.preview_job=self.root.after(140,self.render_preview)
        if self.save_job: self.root.after_cancel(self.save_job)
        self.save_job=self.root.after(350,self.save)

    def color_changed(self,k):
        val=self.color_vars[k].get()
        if HEX.fullmatch(val): self.swatches[k].configure(bg=val,activebackground=val); self.changed()

    def validate_color(self,k):
        if not HEX.fullmatch(self.color_vars[k].get()): self.color_vars[k].set(self.settings['colors'][k])

    def pick_color(self,k):
        self.validate_color(k); result=colorchooser.askcolor(color=self.color_vars[k].get(),title=PALETTE[k][0],parent=self.root)[1]
        if result: self.color_vars[k].set(result.upper())

    def reset_colors(self):
        if messagebox.askyesno('Reset colours','Restore all default colours?',parent=self.root):
            for k,v in DEFAULT_COLORS.items(): self.color_vars[k].set(v)

    def browse(self,k):
        initial=self.vars[k].get() or self.vars['source'].get()
        folder=filedialog.askdirectory(initialdir=initial if Path(initial).is_dir() else str(Path.home()),parent=self.root)
        if folder:
            self.vars[k].set(folder)
            if k=='source': self.refresh(new_folder=True)

    def refresh(self,initial=False,new_folder=False):
        old_names={self.files[i].name for i in self.listbox.curselection() if i<len(self.files)}
        all_selected=len(old_names)==len(self.files)
        old_dir=self.files[0].parent if self.files else None
        folder=Path(self.vars['source'].get() or '.')
        if not folder.is_dir(): self.status.set('Source folder not found. Choose an existing folder.'); return False
        try: files=sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower()=='.kl'),key=lambda p:p.name.lower())
        except OSError as e: self.status.set(str(e)); return False
        if initial: old_names=set(self.settings['selected']); all_selected=self.settings['all_files']
        elif new_folder or (old_dir is not None and folder.resolve()!=old_dir.resolve()): all_selected=True
        self.refreshing=True; self.files=files; self.listbox.delete(0,'end')
        for i,p in enumerate(files):
            self.listbox.insert('end',p.name)
            if all_selected or p.name in old_names: self.listbox.selection_set(i)
        values=['Example']+[p.name for p in files]; self.preview_combo.configure(values=values)
        previous=self.settings['preview'] if initial else self.preview_var.get()
        self.preview_var.set(previous if previous in values else (files[0].name if files else 'Example'))
        self.refreshing=False; self.status.set(f'{len(files)} KAREL files found. Settings save automatically.'); self.changed(); return True

    def selection_changed(self,event=None):
        if self.refreshing: return
        self.changed()

    def select_all(self): self.listbox.selection_set(0,'end'); self.changed()
    def select_none(self): self.listbox.selection_clear(0,'end'); self.changed()

    def render_preview(self):
        self.preview_job=None; s=self.collect(); c=s['colors']; cv=self.preview
        previous_y=cv.yview()[0]; previous_x=cv.xview()[0]
        cv.delete('all'); cv.configure(bg=c['background'])
        path=next((p for p in self.files if p.name==self.preview_var.get()),None)
        try: text=read_source(path) if path else SAMPLE
        except OSError as e: self.status.set(str(e)); text=SAMPLE
        lines,levels,spans=source_data(text,s['tab_size'])
        self.preview_font=tkfont.Font(family='Consolas' if 'Consolas' in tkfont.families() else tkfont.nametofont('TkFixedFont').actual('family'),size=max(9,round(s['font_size']+2)))
        f=self.preview_font; cell=f.measure('M'); row=max(f.metrics('linespace')+2,round(f.metrics('linespace')*s['spacing'])); x0=18+(max(3,len(str(len(lines))))*cell+18 if s['line_numbers'] else 0); y0=20
        for i,(line,level,parts) in enumerate(zip(lines,levels,spans),1):
            y=y0+(i-1)*row
            if s['guides']:
                for col in range(0,level,s['indent']):
                    x=x0+(col+.15)*cell; cv.create_line(x,y-2,x,y+row-2,fill=c['guide'])
            if s['line_numbers']: cv.create_text(x0-15,y,anchor='ne',text=str(i),font=f,fill=c['line_number'])
            for a,b,k in parts:
                if line[a:b].strip(): cv.create_text(x0+a*cell,y,anchor='nw',text=line[a:b],font=f,fill=c[k])
        cv.configure(scrollregion=(0,0,x0+max(map(len,lines))*cell+25,y0+len(lines)*row+20)); cv.yview_moveto(previous_y); cv.xview_moveto(previous_x)

    def export_selected(self):
        # Re-scan before exporting, so newly created files join the batch when all are selected.
        if not self.refresh():
            messagebox.showwarning('Source folder','Choose an existing source folder.',parent=self.root); return
        s=self.collect(); paths=[self.files[i] for i in self.listbox.curselection()]
        if not paths: messagebox.showinfo('No files','Choose a folder with .KL files and select at least one.',parent=self.root); return
        self.save(); self.export_button.configure(state='disabled'); outputs=[]; errors=[]
        try:
            for path in paths:
                self.status.set(f'Exporting {path.name}…'); self.root.update_idletasks()
                try: outputs.append(export_pdf(path,s))
                except Exception as e: errors.append(f'{path.name}: {e}')
        finally: self.export_button.configure(state='normal')
        self.status.set(f'Created {len(outputs)} PDF(s); {len(errors)} error(s). Ready for another export.')
        detail='\n'.join(str(p) for p in outputs[:12]); detail += f'\n… and {len(outputs)-12} more' if len(outputs)>12 else ''
        if errors: messagebox.showwarning('Export results',f'{len(outputs)} PDF(s) created.\n\n{detail}\n\nErrors:\n'+'\n'.join(errors[:12]),parent=self.root)
        else: messagebox.showinfo('Export complete',f'{len(outputs)} PDF(s) created.\n\n{detail}\n\nThe application remains open.',parent=self.root)

    def open_output(self):
        p=Path(self.vars['output'].get() or self.vars['source'].get() or '.')
        if not p.is_dir(): messagebox.showinfo('Output folder','This folder does not exist yet.',parent=self.root); return
        try:
            if os.name=='nt': os.startfile(str(p.resolve()))
            else:
                import subprocess
                subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p.resolve())])
        except OSError as e: messagebox.showerror('Cannot open folder',str(e),parent=self.root)

    def close(self):
        if self.preview_job: self.root.after_cancel(self.preview_job)
        self.save(); self.root.destroy()


def main():
    root=tk.Tk(); Studio(root); root.mainloop()


if __name__=='__main__': main()
