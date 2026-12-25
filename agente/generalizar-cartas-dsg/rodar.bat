@echo off
rem Procura o Python do QGIS e chama o generalizador. Para forcar uma versao do QGIS:
rem   set "QGIS_PYTHON=C:\Program Files\QGIS 3.40.0\bin\python-qgis.bat"
setlocal
set "PY=%QGIS_PYTHON%"
if defined PY goto achou
for /d %%D in ("%ProgramFiles%\QGIS*" "C:\OSGeo4W*" "%LOCALAPPDATA%\Programs\OSGeo4W*") do call :testa "%%~D"
if not defined PY (
  echo QGIS nao encontrado. Defina QGIS_PYTHON com o caminho do python-qgis.bat.
  exit /b 2
)
:achou
set PYTHONUTF8=1
call "%PY%" "%~dp0generalizador_dsg\linha_de_comando.py" %*
exit /b %ERRORLEVEL%
:testa
if exist "%~1\bin\python-qgis-ltr.bat" set "PY=%~1\bin\python-qgis-ltr.bat"
if exist "%~1\bin\python-qgis.bat" set "PY=%~1\bin\python-qgis.bat"
goto :eof
