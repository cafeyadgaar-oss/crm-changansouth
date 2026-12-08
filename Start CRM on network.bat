@echo off
rem Same as "Start CRM", but other PCs on the showroom network can open it too.
rem Windows may ask to allow Python through the firewall: click "Allow".
call "%~dp0Start CRM.bat" --lan
