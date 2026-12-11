"""Excel import/export of the shared directory using explicit, stable columns."""
from pathlib import Path
from io import BytesIO
from base64 import b64decode
from tempfile import TemporaryDirectory
from openpyxl.drawing.image import Image as ExcelImage

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

HEADERS = {
    'teams': (('Team name','name'),('Short name','shortName'),('Country Code','country'),('Logo','logo')),
    'players': (('Username','nickname'),('SteamID64','accountId'),('First Name','firstName'),
                ('Last Name','lastName'),('Country Code','country'),('Team Name','teamName'),('Coach','coach'),('Role','role'),('Photo','photo')),
}


def save_excel(path, kind, directory=None):
    book=Workbook()
    sheet=book.active
    sheet.title='Teams' if kind=='teams' else 'Players'
    columns=HEADERS[kind]
    sheet.append([label for label,_ in columns])
    if directory is not None:
        data=directory.snapshot()
        names={t['id']:t['name'] for t in data['teams']}
        for row in data[kind]:
            if row.get('archived'):continue
            values={**row}
            if kind=='players':
                values['accountId']=str(76561197960265728+row['accountId']) if row['accountId'] else ''
                values['teamName']=names.get(row['teamId'],'')
            sheet.append([values.get(key,'') if key not in ('logo','photo') else '' for _,key in columns])
            image_key='logo' if kind=='teams' else 'photo'
            if row.get(image_key):
                from .tournaments import LOGO_PREFIX,validate_team_logo
                raw=b64decode(validate_team_logo(row[image_key])[len(LOGO_PREFIX):])
                image=ExcelImage(BytesIO(raw));scale=min(64/image.width,64/image.height,1)
                image.width*=scale;image.height*=scale
                sheet.add_image(image,sheet.cell(sheet.max_row,len(columns)).coordinate)
                sheet.row_dimensions[sheet.max_row].height=52
            # Ensure user-provided strings remain literal spreadsheet data.
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value,str):
                    cell.data_type='s'
    for cell in sheet[1]:
        cell.font=Font(color='201A11',bold=True)
        cell.fill=PatternFill('solid',fgColor='EDB866')
        sheet.column_dimensions[cell.column_letter].width=25 if cell.column!=2 or kind!='players' else 24
    if kind=='players':
        for cell in list(sheet.columns)[1][1:]:
            cell.number_format='@'
    sheet.freeze_panes='A2'
    sheet.auto_filter.ref=sheet.dimensions
    book.save(path)


def load_excel(path,kind,*,sheet_name=None,allow_empty=False):
    path=Path(path)
    if path.stat().st_size>20*1024*1024:
        raise ValueError('Размер Excel превышает 20 МБ.')
    book=load_workbook(path,read_only=False,data_only=False)
    try:
        sheet=book[sheet_name] if sheet_name else book.active
        iterator=sheet.iter_rows(values_only=False)
        header=next(iterator,None)
        columns=HEADERS[kind]
        names={str(c.value or '').strip().casefold():i for i,c in enumerate(header or [])}
        indexes={key:names[label.casefold()] for label,key in columns if label.casefold() in names}
        required='name' if kind=='teams' else 'nickname'
        if required not in indexes:
            raise ValueError('Не найден обязательный столбец. Скачайте шаблон Excel.')
        image_key='logo' if kind=='teams' else 'photo'
        images={}
        if image_key in indexes:
            from .tournament_panel import read_team_logo
            for image in sheet._images:
                anchor=getattr(image.anchor,'_from',None)
                if anchor is None or anchor.col!=indexes[image_key]:continue
                if anchor.row+1 in images:raise ValueError('Несколько изображений в одной строке.')
                with TemporaryDirectory() as temporary:
                    source=Path(temporary)/'image.png'
                    source.write_bytes(image._data())
                    images[anchor.row+1]=read_team_logo(source)
        result=[]
        for row_no,row in enumerate(iterator,2):
            values={}
            for _,key in columns:
                if key==image_key:
                    if row_no in images:values[key]=images[row_no]
                    continue
                index=indexes.get(key)
                cell=row[index] if index is not None and index<len(row) else None
                if cell and cell.data_type=='f':
                    raise ValueError('Формулы в каталоге не поддерживаются.')
                value=cell.value if cell else None
                if key=='accountId' and isinstance(value,(int,float)):
                    # Excel rounds 17-digit numbers. Require the original text
                    # for SteamID64; shorter Account IDs are exact integers.
                    if value>=10**15 or int(value)!=value:
                        raise ValueError('SteamID64 в Excel должен быть сохранён как текст.')
                    value=str(int(value))
                if key=='coach':
                    value=value is True or str(value or '').strip().casefold() in ('1','true','yes','да')
                values[key]=value if value is not None else ''
            if not any(values.values()):continue
            result.append(values)
            if len(result)>10000:raise ValueError('Не более 10 000 записей за один импорт.')
        if not result and not allow_empty:
            raise ValueError('В Excel нет записей для импорта.')
        return result
    finally:book.close()


def load_round_pairs(path, team_rows):
    """Match the names in a prepared Round 1 sheet to stable tournament IDs."""
    path=Path(path)
    if path.stat().st_size>20*1024*1024:raise ValueError('Размер Excel превышает 20 МБ.')
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        sheet=book['Round 1'] if 'Round 1' in book.sheetnames else book.active
        rows=sheet.iter_rows(values_only=True)
        header=next(rows,())
        indexes={str(x or '').casefold().strip():i for i,x in enumerate(header)}
        if not {'team a','team b'}<=set(indexes):raise ValueError('В Excel нужны столбцы Team A и Team B.')
        names={r['name'].casefold().strip():r['teamId'] for r in team_rows}
        pairs=[];dates=[]
        for row in rows:
            def value(column):
                i=indexes.get(column)
                return str(row[i] or '').strip() if i is not None and i<len(row) else ''
            a,b=value('team a'),value('team b')
            if not a and not b:continue
            if a.casefold() not in names or b and b.casefold() not in names:
                raise ValueError('Команда из пары не найдена среди участников Swiss: '+a+' / '+b)
            pairs.append([names[a.casefold()],names.get(b.casefold())])
            dates.append(value('date')[:16].replace(' ','T'))
        return pairs,dates
    finally:book.close()


def load_swiss_setup(path):
    """Prepared tournament workbook. No existing tournament is overwritten."""
    teams=load_excel(path,'teams',sheet_name='Teams')
    names=[str(t['name']).strip() for t in teams]
    if len(names)<2 or len(set(n.casefold() for n in names))!=len(names):
        raise ValueError('В листе Teams нужны уникальные названия команд.')
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        if 'Tournament' not in book.sheetnames:raise ValueError('Нет листа Tournament.')
        values={}
        for row in book['Tournament'].iter_rows(min_row=2,values_only=True):
            if row and row[0] is not None:values[str(row[0]).strip()]=row[1] if len(row)>1 else ''
        if values.get('Structure')!='Swiss':raise ValueError('Поддерживается заготовка Swiss.')
        setup={'name':str(values.get('Name','')).strip(),'best_of':int(values.get('BO',1)),
               'qualify':int(values.get('Wins to qualify',3)),'eliminate':int(values.get('Losses to eliminate',3)),
               'playoff_format':str(values.get('Playoff format','single')),'playoff_best_of':int(values.get('Playoff BO',3))}
        players_present='Players' in book.sheetnames
        if 'Schedule' in book.sheetnames:
            slots=[]
            for row in book['Schedule'].iter_rows(min_row=2,values_only=True):
                if not row[0]:continue
                num,round_no,wins,losses,date,*_=row
                slots.append({'number':int(num),'round':int(round_no),'wins':int(wins),'losses':int(losses),'date':str(date or '')})
            setup['swiss_slots']=slots
        if 'Playoff Schedule' in book.sheetnames:
            slots=[]
            for row in book['Playoff Schedule'].iter_rows(min_row=2,values_only=True):
                if not row[0]:continue
                title,date,*_=row
                slots.append({'label':str(title),'date':str(date or '')})
            setup['playoff_slots']=slots
    finally:book.close()
    image_book=load_workbook(path,read_only=False,data_only=False)
    try:
        images=image_book['Tournament']._images
        if images:
            if len(images)!=1:raise ValueError('В листе Tournament должен быть один логотип турнира.')
            from .tournament_panel import read_team_logo
            with TemporaryDirectory() as temp:
                source=Path(temp)/'logo.png';source.write_bytes(images[0]._data())
                setup['logo']=read_team_logo(source)
    finally:image_book.close()
    players=load_excel(path,'players',sheet_name='Players',allow_empty=True) if players_present else []
    pairs,dates=load_round_pairs(path,[{'name':name,'teamId':name} for name in names])
    return setup,teams,pairs,dates,players


def load_tournament_setup(path):
    """Dispatch the prepared, explicit tournament workbook without changing Swiss imports."""
    path=Path(path)
    if path.stat().st_size>20*1024*1024:raise ValueError('Размер Excel превышает 20 МБ.')
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        if 'Tournament' not in book.sheetnames:raise ValueError('Нет листа Tournament.')
        values={str(r[0]).strip():r[1] for r in book['Tournament'].iter_rows(min_row=2,values_only=True)
                if len(r)>1 and r[0] is not None}
    finally:book.close()
    if values.get('Structure')=='Swiss':return 'Swiss',load_swiss_setup(path)
    if values.get('Structure')=='Groups':return 'Groups',load_group_setup(path,values)
    raise ValueError('Поддерживаются заготовки Swiss и Groups.')


def load_group_setup(path,values):
    """Read a round-robin tournament, exact schedule, results and playoff dates."""
    from datetime import datetime
    teams=load_excel(path,'teams',sheet_name='Teams')
    names={str(t['name']).strip().casefold():str(t['name']).strip() for t in teams}
    if len(names)<2 or len(names)!=len(teams):raise ValueError('В листе Teams нужны уникальные названия команд.')
    def integer(value,default=None):
        if value is None or value=='':
            if default is not None:return default
            raise ValueError('Не заполнено числовое поле турнира.')
        if type(value) is int:return value
        if isinstance(value,str) and value.strip().lstrip('-').isdigit():return int(value)
        raise ValueError('Числовые поля должны быть целыми.')
    def date_text(value):
        if value is None or value=='':return ''
        result=value.isoformat(timespec='minutes') if isinstance(value,datetime) else str(value).strip().replace(' ','T')
        if len(result)>32:raise ValueError('Некорректная дата серии.')
        datetime.fromisoformat(result)
        return result
    setup={'name':str(values.get('Name','')).strip(),
           'group_best_of':integer(values.get('Group BO'),2),'advancing':integer(values.get('Advancing'),4),
           'playoff_format':str(values.get('Playoff format','single')),'playoff_best_of':integer(values.get('Playoff BO'),3),
           'draw_points':integer(values.get('Draw points'),1),
           'points':{'win':integer(values.get('Win points'),3),'loss':integer(values.get('Loss points'),0)}}
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        def rows(sheet,headers):
            if sheet not in book.sheetnames:raise ValueError('Нет листа '+sheet+'.')
            data=book[sheet].iter_rows()
            header=next(data,())
            indexes={str(c.value or '').strip().casefold():i for i,c in enumerate(header)}
            if not set(headers)<=set(indexes):raise ValueError('Не хватает столбцов в листе '+sheet+'.')
            for row in data:
                if not any(c.value is not None for c in row):continue
                if any(c.data_type=='f' for c in row):raise ValueError('Формулы в расписании не поддерживаются.')
                yield [row[indexes[h]].value if indexes[h]<len(row) else None for h in headers]
        series=[]
        for label,group,a,b,date,left,right in rows('Group Schedule',('series','group','team a','team b','date','score a','score b')):
            a,b=names.get(str(a or '').strip().casefold()),names.get(str(b or '').strip().casefold())
            label=str(label or '').strip();group=str(group or '').strip()
            if not a or not b or a==b or not label or not group:raise ValueError('Некорректная пара группового этапа.')
            if (left is None)!=(right is None):raise ValueError('Укажите оба значения счёта.')
            series.append({'label':label,'group':group,'teams':[a,b],'date':date_text(date),
                           'score':[integer(left,0),integer(right,0)]})
        if not series or len(series)>4096:raise ValueError('Некорректное число групповых серий.')
        slots=[];formats=[]
        if 'Playoff Schedule' in book.sheetnames:
            for label,date,best in rows('Playoff Schedule',('series','date','bo')):
                slots.append({'label':str(label or '').strip(),'date':date_text(date)})
                formats.append(integer(best,setup['playoff_best_of']))
        setup['playoff_slots']=slots
        setup['playoff_formats']=formats
        players_present='Players' in book.sheetnames
    finally:book.close()
    image_book=load_workbook(path,read_only=False,data_only=False)
    try:
        images=image_book['Tournament']._images
        if images:
            if len(images)!=1:raise ValueError('В листе Tournament должен быть один логотип турнира.')
            from .tournament_panel import read_team_logo
            with TemporaryDirectory() as temp:
                source=Path(temp)/'logo.png';source.write_bytes(images[0]._data())
                setup['logo']=read_team_logo(source)
    finally:image_book.close()
    players=load_excel(path,'players',sheet_name='Players',allow_empty=True) if players_present else []
    return setup,teams,series,players
