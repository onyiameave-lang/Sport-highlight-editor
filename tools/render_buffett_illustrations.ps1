param(
    [string]$Project = (Join-Path $PSScriptRoot "..\assets\finance\buffett_investing_lessons_project.json"),
    [string]$OutDir = (Join-Path $PSScriptRoot "..\output\finance\warren-buffett-investing-lessons\illustrations")
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$payload = Get-Content -LiteralPath $Project -Raw -Encoding UTF8 | ConvertFrom-Json
$beats = $payload.timeline | ForEach-Object { $_.beats }
$W=1280; $H=720
$bg1=[System.Drawing.Color]::FromArgb(255,12,21,39); $bg2=[System.Drawing.Color]::FromArgb(255,19,36,58)
$ink=[System.Drawing.Color]::FromArgb(255,244,247,252); $muted=[System.Drawing.Color]::FromArgb(255,168,184,205)
$teal=[System.Drawing.Color]::FromArgb(255,89,225,190); $gold=[System.Drawing.Color]::FromArgb(255,255,195,86)
$blue=[System.Drawing.Color]::FromArgb(255,96,150,245); $coral=[System.Drawing.Color]::FromArgb(255,255,130,101)
$fontLabel=New-Object System.Drawing.Font("Arial",15,[System.Drawing.FontStyle]::Bold)
$fontBig=New-Object System.Drawing.Font("Arial",27,[System.Drawing.FontStyle]::Bold)
$fontMed=New-Object System.Drawing.Font("Arial",19,[System.Drawing.FontStyle]::Bold)
$fmt=New-Object System.Drawing.StringFormat; $fmt.Alignment=[System.Drawing.StringAlignment]::Center; $fmt.LineAlignment=[System.Drawing.StringAlignment]::Center
function B($c){return New-Object System.Drawing.SolidBrush($c)}
function P($c,[single]$w=4){$p=New-Object System.Drawing.Pen($c,$w);$p.StartCap=[System.Drawing.Drawing2D.LineCap]::Round;$p.EndCap=[System.Drawing.Drawing2D.LineCap]::Round;return $p}
function L($g,$c,[single]$w,[single]$x1,[single]$y1,[single]$x2,[single]$y2){$p=P $c $w;$g.DrawLine($p,$x1,$y1,$x2,$y2);$p.Dispose()}
function C($g,$c,[single]$x,[single]$y,[single]$d){$b=B $c;$g.FillEllipse($b,$x,$y,$d,$d);$b.Dispose()}
function RoundBox($g,$c,[single]$x,[single]$y,[single]$w,[single]$h,[single]$r=18){$b=B $c;$q=New-Object System.Drawing.Drawing2D.GraphicsPath;$q.AddArc($x,$y,$r,$r,180,90);$q.AddArc($x+$w-$r,$y,$r,$r,270,90);$q.AddArc($x+$w-$r,$y+$h-$r,$r,$r,0,90);$q.AddArc($x,$y+$h-$r,$r,$r,90,90);$q.CloseFigure();$g.FillPath($b,$q);$b.Dispose();$q.Dispose()}
function T($g,$s,$f,$c,[single]$x,[single]$y,[single]$w,[single]$h){$b=B $c;$g.DrawString($s,$f,$b,(New-Object System.Drawing.RectangleF($x,$y,$w,$h)),$fmt);$b.Dispose()}
function Stick($g,[single]$x,[single]$y,[int]$pose,$shirt){
    $head=42; C $g $ink ($x-21) ($y-190) $head; $outline=P $bg1 2;$g.DrawEllipse($outline,($x-21),($y-190),$head,$head);$outline.Dispose()
    C $g $bg1 ($x-8) ($y-173) 3;C $g $bg1 ($x+5) ($y-173) 3;L $g $bg1 2 ($x-6) ($y-160) ($x+7) ($y-160)
    RoundBox $g $shirt ($x-29) ($y-142) 58 84 18;L $g $ink 2 $x ($y-131) $x ($y-73)
    $arm1=@(@(-42,-98),@(-58,-120),@(-65,-93),@(-54,-140),@(-68,-108))[$pose%5]
    $arm2=@(@(41,-98),@(59,-105),@(64,-122),@(66,-148),@(57,-90))[$pose%5]
    L $g $ink 8 $x ($y-131) ($x+$arm1[0]) ($y+$arm1[1]);L $g $ink 8 $x ($y-131) ($x+$arm2[0]) ($y+$arm2[1])
    L $g $ink 9 $x ($y-63) ($x-25) ($y-3);L $g $ink 9 $x ($y-63) ($x+25) ($y-3)
    L $g $gold 6 ($x-38) $y ($x-12) $y;L $g $gold 6 ($x+12) $y ($x+38) $y
}
function Node($g,[single]$x,[single]$y,$label,$color){RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) ($x-68) ($y-23) 136 48 16;RoundBox $g $color ($x-68) ($y-23) 7 48 4;T $g $label $fontLabel $ink ($x-56) ($y-20) 112 42}
function Coin($g,[single]$x,[single]$y,[single]$d,$color){C $g $color $x $y $d;T $g "$" $fontLabel ([System.Drawing.Color]::FromArgb(255,24,34,50)) $x ($y+2) $d ($d-2)}
function Art($g,$kind,[int]$n){
    $colors=@($teal,$gold,$blue,$coral);$a=$colors[$n%$colors.Count];$cx=820;$cy=420
    switch($kind){
      'opening' { RoundBox $g ([System.Drawing.Color]::FromArgb(255,30,48,72)) 680 300 390 220 26;RoundBox $g ([System.Drawing.Color]::FromArgb(255,242,247,252)) 735 332 280 153 14;T $g 'OWNER NOTES' $fontMed ([System.Drawing.Color]::FromArgb(255,27,42,62)) 735 345 280 48;for($j=0;$j -lt 4;$j++){L $g ([System.Drawing.Color]::FromArgb(255,111,134,160)) 3 775 (410+$j*20) 960 (410+$j*20)};Coin $g 1025 445 35 $gold }
      'owner' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) 745 325 310 194 20;RoundBox $g $a 735 310 330 22 9;L $g $gold 9 785 312 850 266;L $g $gold 9 850 266 920 312;T $g 'A REAL BUSINESS' $fontMed $ink 760 379 280 40;for($j=0;$j -lt 3;$j++){RoundBox $g ([System.Drawing.Color]::FromArgb(255,54,78,108)) (785+$j*75) 440 56 43 9};L $g $teal 5 1100 360 1100 486;L $g $teal 5 1078 486 1122 486;T $g 'OWNER' $fontLabel $teal 1035 520 130 35 }
      'business' {Node $g 700 360 'CUSTOMERS' $blue;Node $g 930 360 'PRODUCT' $gold;Node $g 1080 500 'CASH' $teal;L $g $muted 5 770 360 855 360;L $g $muted 5 1000 373 1060 458;L $g $teal 4 700 450 700 505;T $g 'VALUE IS EARNED OVER TIME' $fontLabel $muted 740 555 410 38 }
      'circle' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) 870 345 235 150 24;RoundBox $g $a 855 330 265 20 8;T $g 'WHAT I KNOW' $fontMed $ink 870 384 235 46;C $g ([System.Drawing.Color]::FromArgb(55,89,225,190)) 735 270 300;$pen=P $teal 5;$g.DrawEllipse($pen,735,270,300,300);$pen.Dispose();T $g 'LEARN' $fontLabel $muted 720 585 150 34;T $g 'ASK' $fontLabel $gold 1020 585 120 34 }
      'patience' {L $g ([System.Drawing.Color]::FromArgb(255,66,89,116)) 12 700 540 1120 540;for($j=0;$j -lt 5;$j++){Coin $g (740+$j*72) (495-$j*34) 32 $colors[$j%4]};T $g 'WAIT FOR A CLEAR IDEA' $fontMed $ink 740 300 380 46;C $g $a 930 265 90;T $g 'TIME' $fontLabel $ink 930 288 90 42 }
      'moat' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) 840 350 240 160 24;RoundBox $g $a 830 335 260 20 8;T $g 'TRUSTED SHOP' $fontMed $ink 855 384 210 46;for($j=0;$j -lt 5;$j++){RoundBox $g ([System.Drawing.Color]::FromArgb(255,52,80,110)) (790+$j*65) 510 52 55 8};L $g $gold 5 790 510 1145 510;T $g 'ADVANTAGE' $fontLabel $gold 870 575 190 35 }
      'moat_change' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) 840 350 240 160 24;T $g 'CUSTOMERS' $fontLabel $ink 865 390 185 40;L $g $coral 6 760 355 825 390;L $g $coral 6 760 355 780 420;L $g $gold 6 1110 330 1170 390;L $g $gold 6 1170 390 1110 450;T $g 'ADVANTAGES CAN FADE' $fontLabel $coral 830 555 275 38 }
      'management' {C $g $blue 760 355 100;C $g $gold 1030 355 100;RoundBox $g ([System.Drawing.Color]::FromArgb(255,37,58,84)) 818 457 250 75 22;L $g $teal 8 830 457 900 410;L $g $teal 8 1055 457 985 410;T $g 'TRUST + ACCOUNTABILITY' $fontLabel $ink 780 560 335 38 }
      'cashflow' {for($j=0;$j -lt 4;$j++){RoundBox $g ([System.Drawing.Color]::FromArgb(255,39,61,88)) (700+$j*110) 360 90 160 18;RoundBox $g $colors[$j%4] (700+$j*110) 360 (24+($n*17+$j*23)%58) 160 14;T $g @('SALES','COSTS','INVEST','CASH')[$j] $fontLabel $ink (700+$j*110) 530 90 32};L $g $gold 4 760 325 1110 325 }
      'price_value' {L $g $gold 7 930 330 930 520;L $g $gold 7 830 520 1030 520;L $g $gold 5 820 360 1040 360;L $g $gold 5 850 360 820 440;L $g $gold 5 990 360 1040 440;L $g $blue 4 785 445 850 445;L $g $blue 4 1010 445 1075 445;RoundBox $g $coral 790 445 60 55 12;RoundBox $g $teal 1010 427 65 73 12;T $g 'PRICE' $fontLabel $ink 765 510 110 35;T $g 'VALUE' $fontLabel $ink 995 510 110 35 }
      'valuation' {for($j=0;$j -lt 5;$j++){$h=65+($j*27);RoundBox $g $colors[$j%4] (720+$j*75) (520-$h) 48 $h 12};L $g $muted 3 695 520 1110 520;L $g $gold 3 860 315 860 560;L $g $gold 3 950 315 950 560;RoundBox $g ([System.Drawing.Color]::FromArgb(70,255,195,86)) 860 315 90 245 10;T $g 'RANGE, NOT A PRECISE ANSWER' $fontLabel $ink 735 570 400 36 }
      'margin' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,39,61,88)) 720 455 410 82 20;RoundBox $g $a 720 455 125 82 18;RoundBox $g $gold 1035 455 95 82 18;T $g 'ESTIMATED VALUE' $fontLabel $ink 730 390 260 40;T $g 'PRICE' $fontLabel $ink 995 390 150 40;T $g 'ROOM FOR ERROR' $fontLabel $muted 790 555 320 38 }
      'compounding' {for($j=0;$j -lt 8;$j++){$h=24+($j*$j*4);$x=700+$j*50;RoundBox $g $colors[$j%4] $x (530-$h) 35 $h 10};L $g $muted 3 680 530 1120 530;L $g $teal 7 700 500 800 470;L $g $teal 7 800 470 900 410;L $g $teal 7 900 410 1000 340;L $g $teal 7 1000 340 1100 280;for($j=0;$j -lt 5;$j++){Coin $g (730+$j*85) (265+($j%2)*42) 28 $gold};T $g 'REINVEST + TIME' $fontMed $ink 825 570 300 40 }
      'patience_clock' {$pen=P $a 7;$g.DrawEllipse($pen,850,300,190,190);$pen.Dispose();L $g $ink 6 945 395 945 335;L $g $ink 6 945 395 1005 415;for($j=0;$j -lt 8;$j++){$ang=$j*[Math]::PI/4;$x=945+[Math]::Sin($ang)*76;$y=395-[Math]::Cos($ang)*76;C $g $gold ($x-5) ($y-5) 10};T $g 'CHECK THE FACTS, NOT THE CLOCK' $fontLabel $ink 745 540 410 38 }
      'market' {for($j=0;$j -lt 16;$j++){$x=700+$j*27;$h=40+((($j*43+$n*17)%115));RoundBox $g ([System.Drawing.Color]::FromArgb(255,42,61,84)) $x (520-$h) 18 $h 7};L $g $teal 6 710 480 790 450;L $g $teal 6 790 450 875 478;L $g $teal 6 875 478 955 385;L $g $teal 6 955 385 1040 405;L $g $teal 6 1040 405 1120 330;T $g 'QUOTE ≠ INSTRUCTION' $fontMed $gold 775 555 330 42 }
      'crowd' {for($j=0;$j -lt 7;$j++){C $g ([System.Drawing.Color]::FromArgb(255,113,136,162)) (750+$j*52) 370 30;L $g ([System.Drawing.Color]::FromArgb(255,113,136,162)) 8 (765+$j*52) 403 (765+$j*52) 490};Stick $g 1090 530 ($n%5) $teal;T $g 'PAUSE. THINK. THEN ACT.' $fontMed $gold 740 555 345 40 }
      'risk' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,39,61,88)) 700 430 430 80 18;RoundBox $g $coral 700 430 170 80 18;RoundBox $g $gold 960 430 170 80 18;T $g 'VISIBLE PRICE SWINGS' $fontLabel $ink 700 370 230 42;T $g 'LASTING LOSS' $fontLabel $ink 930 370 220 42;L $g $muted 3 875 400 875 540;T $g 'ASK WHAT CAN BREAK' $fontLabel $teal 800 550 280 38 }
      'leverage' {L $g $gold 9 730 470 1110 390;L $g $muted 7 920 390 920 550;RoundBox $g $blue 735 440 130 60 16;RoundBox $g $coral 990 345 130 60 16;T $g 'BORROWING AMPLIFIES THE MOVE' $fontLabel $ink 730 560 405 42 }
      'mistakes' {L $g $muted 8 700 475 830 475;L $g $muted 8 830 475 930 385;L $g $coral 8 830 475 930 565;L $g $teal 8 930 385 1090 385;L $g $gold 8 930 565 1090 565;C $g $coral 825 470 16;T $g 'REVIEW' $fontLabel $teal 1030 355 120 40;T $g 'REVISE' $fontLabel $gold 1030 580 120 40;T $g 'LEARN, THEN UPDATE' $fontLabel $ink 770 620 360 36 }
      'berkshire_context' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,38,59,85)) 805 340 250 165 24;T $g 'BERKSHIRE' $fontMed $ink 825 395 210 45;foreach($xy in @(@(700,300),@(1100,300),@(700,530),@(1100,530))){C $g $colors[($xy[0]+$n)%4] $xy[0] $xy[1] 60};L $g $muted 4 760 330 820 365;L $g $muted 4 1060 365 1110 330;L $g $muted 4 760 530 820 475;L $g $muted 4 1060 475 1110 530;T $g 'UNUSUAL SCALE + STRUCTURE' $fontLabel $gold 770 590 330 38 }
      'diversification' {for($j=0;$j -lt 4;$j++){RoundBox $g ([System.Drawing.Color]::FromArgb(255,38,59,85)) (690+$j*115) 385 92 135 15;RoundBox $g $colors[$j] (678+$j*115) 368 116 22 9;for($k=0;$k -lt 3;$k++){Coin $g (700+$j*115+$k*26) (420+($k%2)*37) 19 $colors[($j+$k)%4]}};T $g 'SPREAD EXPOSURE' $fontMed $ink 750 560 390 42 }
      'record' {L $g $muted 3 700 520 1130 520;L $g $muted 3 700 300 700 520;L $g $teal 6 720 500 810 460;L $g $teal 6 810 460 900 430;L $g $teal 6 900 430 990 350;L $g $teal 6 990 350 1090 330;RoundBox $g $coral 1080 300 66 66 18;T $g 'PAST' $fontLabel $muted 720 560 100 34;T $g 'FUTURE?' $fontLabel $gold 1020 560 160 34 }
      'checklist' {for($j=0;$j -lt 4;$j++){RoundBox $g ([System.Drawing.Color]::FromArgb(255,38,59,85)) 730 (320+$j*62) 390 48 14;RoundBox $g $colors[$j] 745 (332+$j*62) 23 23 7;L $g $bg1 3 750 (343+$j*62) 757 (350+$j*62);L $g $bg1 3 757 (350+$j*62) 766 (336+$j*62);T $g @('UNDERSTAND IT','WHAT CAN LAST?','WHAT CAN BREAK?','WHAT IS THE PRICE?')[$j] $fontLabel $ink 795 (327+$j*62) 300 36} }
      'learning' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,245,241,231)) 755 310 175 220 14;RoundBox $g ([System.Drawing.Color]::FromArgb(255,231,236,245)) 930 310 175 220 14;L $g $a 7 930 315 930 525;for($j=0;$j -lt 4;$j++){L $g ([System.Drawing.Color]::FromArgb(255,101,117,141)) 3 780 (365+$j*34) 900 (365+$j*34);L $g ([System.Drawing.Color]::FromArgb(255,101,117,141)) 3 960 (365+$j*34) 1080 (365+$j*34)};T $g 'KEEP LEARNING' $fontLabel $gold 820 560 220 38 }
      'legacy' {L $g $muted 6 940 500 940 375;L $g $teal 6 940 410 850 330;L $g $teal 6 940 410 1020 320;L $g $teal 6 940 380 880 285;L $g $teal 6 940 380 1005 270;C $g $gold 810 260 46;T $g 'IDEAS GROW WHEN SHARED' $fontLabel $ink 760 555 360 38 }
      'closing' {RoundBox $g ([System.Drawing.Color]::FromArgb(255,35,54,79)) 700 390 420 150 22;RoundBox $g ([System.Drawing.Color]::FromArgb(255,230,237,247)) 750 340 280 122 14;T $g 'THINK LIKE AN OWNER' $fontMed ([System.Drawing.Color]::FromArgb(255,23,41,62)) 755 365 270 55;C $g $gold 1080 285 88;T $g 'PATIENCE' $fontLabel $teal 740 580 180 36;T $g 'JUDGMENT' $fontLabel $blue 875 580 180 36;T $g 'INTEGRITY' $fontLabel $gold 1010 580 170 36 }
      default {Node $g 760 370 'IDEA' $blue;Node $g 1030 470 'VALUE' $teal;L $g $gold 6 830 370 960 440}
    }
}
for($i=0;$i -lt $beats.Count;$i++){
    $beat=$beats[$i];$bmp=New-Object System.Drawing.Bitmap($W,$H);$g=[System.Drawing.Graphics]::FromImage($bmp);$g.SmoothingMode=[System.Drawing.Drawing2D.SmoothingMode]::AntiAlias;$g.TextRenderingHint=[System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $rect=New-Object System.Drawing.Rectangle(0,0,$W,$H);$grad=New-Object System.Drawing.Drawing2D.LinearGradientBrush($rect,$bg1,$bg2,20);$g.FillRectangle($grad,$rect);$grad.Dispose()
    $haze=New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(22,89,225,190));$g.FillEllipse($haze,790,-100,620,620);$haze.Dispose()
    for($x=55;$x -lt $W;$x+=64){L $g ([System.Drawing.Color]::FromArgb(18,150,180,210)) 1 $x 0 $x $H}
    T $g 'MONEY, MADE VISUAL' $fontLabel $muted 54 34 380 40
    T $g ([string]$beat.headline) $fontBig $ink 55 92 1120 58
    $shirt=@($blue,$coral,$teal,$gold)[$i%4]
    Stick $g (245+($i%3)*16) 615 ($i%5) $shirt
    # The recurring, generic investor character is a visual guide, not a portrait of Buffett.
    Art $g ([string]$beat.visual) $i
    RoundBox $g ([System.Drawing.Color]::FromArgb(115,12,21,39)) 62 653 1156 5 5
    $path=Join-Path $OutDir ("scene_{0:D3}.png" -f ($i+1));$bmp.Save($path,[System.Drawing.Imaging.ImageFormat]::Png);$g.Dispose();$bmp.Dispose()
    Write-Progress -Activity 'Drawing original Buffett explainer illustrations' -Status ("{0}/{1}: {2}" -f ($i+1),$beats.Count,$beat.headline) -PercentComplete ((($i+1)*100)/$beats.Count)
}
Write-Progress -Activity 'Drawing original Buffett explainer illustrations' -Completed
Write-Host "Created $($beats.Count) original illustrations in $OutDir"

