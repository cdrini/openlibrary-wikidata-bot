#!/usr/bin/expect

spawn pwb login -dir:/pywikibot
expect "Password*\r"
send -- "$env(PASSWORD)\r"
expect eof
