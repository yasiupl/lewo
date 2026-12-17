\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{lewo}[2026/11/27 Lewo - akty prawne]
\LoadClass[11pt]{article}
\RequirePackage{fontspec}
\RequirePackage[polish]{babel}
\RequirePackage[a4paper,margin=2.2cm]{geometry}
\RequirePackage{tabularx}
\setlength{\parindent}{0pt}
\newcommand{\akt}[2]{{\Large\bfseries #2\par}\smallskip{\small ELI: #1}\par\bigskip}
\newcommand{\dzial}[2]{\bigskip{\centering\bfseries DZIAŁ #1\\ #2\par}\medskip}
\newcommand{\rozdzial}[2]{\bigskip{\centering\bfseries Rozdział #1\\ #2\par}\medskip}
\newcommand{\oddzial}[2]{\medskip{\centering Oddział #1\\ \textit{#2}\par}\smallskip}
\newcommand{\czesc}[2]{\bigskip{\centering\bfseries CZĘŚĆ #1\\ #2\par}\medskip}
\newcommand{\ksiega}[2]{\bigskip{\centering\bfseries KSIĘGA #1\\ #2\par}\medskip}
\newcommand{\tytul}[2]{\bigskip{\centering\bfseries TYTUŁ #1\\ #2\par}\medskip}
\newcommand{\naglowek}[1]{\medskip{\centering\bfseries #1\par}\smallskip}
\newcommand{\art}[2]{\par\smallskip\textbf{Art.~#1.} #2\par}
\newcommand{\paragraf}[2]{\par\hangindent=1em \S~#1. #2\par}
\newcommand{\ust}[2]{\par\hangindent=1em #1. #2\par}
\newcommand{\pkt}[2]{\par\leftskip=1.5em\hangindent=1.2em #1) #2\par\leftskip=0pt}
\newcommand{\lit}[2]{\par\leftskip=3em\hangindent=1.2em #1) #2\par\leftskip=0pt}
\newcommand{\tir}[1]{\par\leftskip=4.5em\hangindent=1em -- #1\par\leftskip=0pt}
\newcommand{\tirr}[1]{\par\leftskip=5.5em\hangindent=1em -- -- #1\par\leftskip=0pt}
\newcommand{\cw}[2]{\par -- #2\par}
\newcommand{\uchylony}{(uchylony)}
\newcommand{\wstep}[1]{#1\par\medskip}
\newcommand{\zalacznik}[2]{\clearpage{\bfseries Załącznik nr #1}\par #2\par}
\newcommand{\wersja}[2]{\clearpage{\bfseries Wersja językowa: #1}\par #2\par}
\newcommand{\tabela}[1]{\par\smallskip{\small\begin{tabular}{|l|l|l|l|}\hline #1\\\hline\end{tabular}}\par\smallskip}
