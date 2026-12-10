#!/usr/bin/python

__license__   = 'GPL v3'
__copyright__ = '2022, Grant Drake based on code from JimmXinu'

'''
Creates an uncompressed zip file for the plugin.
Plugin zips are uncompressed so to not negatively impact calibre load times.

1. Derive the plugin zip filename by reading __init__.py in plugin folder
2. Also derive the version (for printing)

All subfolders of the plugin folder will be included, unless prefixed with '.'
i.e. .build and .tx will not be included in the zip.
'''

import os, zipfile, re, shutil, subprocess
from glob import glob

def addFolderToZip(myZipFile,folder,exclude=[]):
    excludelist=[]
    for ex in exclude:
        excludelist.extend(glob(folder+"/"+ex))
    for file in glob(folder+"/*"):
        if file in excludelist:
            continue
        if os.path.isfile(file):
            myZipFile.write(file, file)
        elif os.path.isdir(file):
            addFolderToZip(myZipFile,file,exclude=exclude)

def getPluginImportName():
    markers = glob('plugin-import-name-*.txt')
    if markers:
        return markers[0][len('plugin-import-name-'):-4]
    return os.path.split(os.getcwd())[1]

def createZipFile(filename,mode,files,exclude=[]):
    myZipFile = zipfile.ZipFile( filename, mode, zipfile.ZIP_STORED ) # Open the zip file for writing
    pluginName = getPluginImportName()
    rewrite_targets = {'common_dialogs.py', 'common_menus.py', 'common_widgets.py'}
    excludelist=[]
    for ex in exclude:
        excludelist.extend(glob(ex))
    for file in files:
        if file in excludelist:
            continue
        if os.path.isfile(file):
            (filepath, arcname) = os.path.split(file)
            if arcname in rewrite_targets:
                with open(file, 'r', encoding='utf-8') as f:
                    content = f.read()
                content = content.replace('from common_', 'from calibre_plugins.' + pluginName + '.common_')
                myZipFile.writestr(arcname, content.encode('utf-8'))
            else:
                myZipFile.write(file, arcname)
        if os.path.isdir(file):
            addFolderToZip(myZipFile,file,exclude=exclude)
    myZipFile.close()
    return (1,filename)

def compileTranslations():
    if not os.path.isdir('translations'):
        return
    po_files = sorted(glob('translations/*.po'))
    if not po_files:
        return
    msgfmt_bin = shutil.which('msgfmt')
    calibre_debug = shutil.which('calibre-debug')
    if not msgfmt_bin and not calibre_debug:
        print('WARNING: Neither msgfmt nor calibre-debug found; skipping translation compilation')
        return
    for po_path in po_files:
        mo_path = os.path.splitext(po_path)[0] + '.mo'
        if msgfmt_bin:
            subprocess.run([msgfmt_bin, '-o', mo_path, po_path], check=True)
        else:
            stem = os.path.splitext(os.path.basename(po_path))[0]
            subprocess.run(
                [calibre_debug, '-c', 'from calibre.translations.msgfmt import main; main()', stem],
                cwd='translations',
                check=True,
            )
    print('Compiled %d translation catalogs' % len(po_files))

def getPluginSubfolders():
    cwd = os.getcwd()
    folders = []
    for subfolder in os.listdir(cwd):
        subfolderPath = os.path.join(cwd, subfolder)
        if os.path.isdir(subfolderPath):
            # Filter out our special development folders like .build, .tx and tests
            if not subfolder.startswith('.') and subfolder != 'tests':
                folders.append(subfolder)
    return folders

def readPluginName():
    initFile = os.path.join(os.getcwd(), '__init__.py')
    if not os.path.exists(initFile):
        print('ERROR: No __init__.py file found for this plugin')
        raise FileNotFoundError(initFile)
    
    zipFileName = None
    with open(initFile, 'r') as file:
        content = file.read()
        nameMatches = re.findall(r"\s+name\s*=\s*\'([^\']*)\'", content)
        if nameMatches: 
            zipFileName = nameMatches[0]+'.zip'
        else:
            raise RuntimeError('Could not find plugin name in __init__.py')
        versionMatches = re.findall(r"\s+version\s*=\s*\(([^\)]*)\)", content)
        if versionMatches: 
            version = versionMatches[0].replace(',','.').replace(' ','')

    print('Plugin v{} will be zipped to: \'{}\''.format(version, zipFileName))
    return zipFileName

if __name__=="__main__":
    
    zipFileName = readPluginName()

    compileTranslations()

    files = getPluginSubfolders()
    exclude = ['*.pyc','*~','*.xcf','build.py','*.po','*.pot']
    files.extend(glob('*.py'))
    files.extend(glob('*.md'))
    files.extend(glob('*.html'))
    files.extend(glob('plugin-import-name-*.txt'))

    createZipFile(zipFileName, "w", files, exclude=exclude)
