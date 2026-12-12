@echo off
title LED Planner - build exe
cd /d "%~dp0"
echo ===== 1/3 Installing libraries =====
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller matplotlib
if errorlevel 1 goto :err
echo ===== 2/3 Running tests =====
set PYTHONIOENCODING=utf-8
python tests\make_samples.py
python tests\test_core.py
if errorlevel 1 goto :err
echo ===== 3/3 Building exe =====
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LEDPlanner --icon app.ico --add-data app.ico;. --collect-data ezdxf --collect-data qtawesome --collect-submodules skimage.morphology --exclude-module matplotlib --exclude-module pandas --exclude-module tkinter --exclude-module pkg_resources --exclude-module setuptools --exclude-module IPython --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module dask --exclude-module pooch --exclude-module imageio --exclude-module tifffile main.py
if errorlevel 1 goto :err
echo.
echo DONE: dist\LEDPlanner.exe
pause
exit /b 0
:err
echo ERROR - see messages above
pause
exit /b 1
