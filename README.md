# YAllamaUI
<img width="1532" height="912" alt="изображение" src="https://github.com/user-attachments/assets/3129a3f4-9803-4b2b-9df2-ef13412732e4" />

A lightweight web home for your AIs!

## Features

* Full formatting support:
  * Markdown
  * Tables
  * Images
  * code
  * LaTeX equations
 
* Chats!
  * Like in any other web ui tho

* Super light:
  
  | Package | Weight |
  | :---: | :---: |
  | YAllamaUI only | ~800KB |
  | YAllamaUI + deps | ~80MB |
  | YAllamaUI + deps + llama.cpp | ~180-500MB |
  
  For example, OpenWebUI alone weighs around 1.5-3GB

* Has multiple backends:
  * **llama.cpp** - downloads separately, lives in /llama in YAllamaUI folder
  * **ollama** - you can connect existing ollama to YAllamaUI
  * **OpenAI-compatible remote** - you can connect almost any AI!

* Accounts and account management:
    * You can create multiple accounts for your friends or for your team
    * You can change their permissions
    * You can set token limit per day for each account

* Full transparency <br>
  You are the one controlling this system:
  * (With llama.cpp backend) You can start, stop, and configure your model in any way!
  * You can see what tools are actually being called during think process

* Multimodal support
  * You can send an image to your AI model via chat
 
* File system access
  * AI can only see and work with its isolated folder and cannot access any other files
  * It can read/write from and to your PC - For example, AI can make an entire architecture!
  * You can access your folder via `File manager`
 
* Tool support
  * At this time, AI has:
    * tree
    * read
    * write
    * edit_lines
    * patch
    * file_ops
    * py
    * sh (not real, running mini-shell inside restricted set of commands)
    * pip_install
    * web_search
    * fetch_url
    * use_skill

* Search support
  * basic DuckDuckGO search included
  * But you can connect SearXNG

## Quick start

Ensure you have python 3.12+ installed (and added to PATH)


### Installing
<details>
  
<summary> <b>For llama.cpp backend</b> </summary>
  
* Download latest release
* Unpack it into favorite folder
* Download latest llama.cpp build for your system and preferences (for example, `llama-b13004-bin-win-cuda-12.4-x64.zip` + `cudart-llama-bin-win-cuda-12.4-x64.zip` to work on **Windows** with **Nvidia** GPU)
* Unpack llama into /llama folder
* Then go to https://huggingface.co and download any AI model in .gguf format
* Put .gguf into /models folder
* open start.bat if you are on **Windows**
* open start.sh (`run ./start.sh`) if you are on **linux**
* it will automatically:
  * Build venv
  * Install dependencies
  * Run web server
* Open 127.0.0.1:8000 (by default)
* Log into admin account (login: admin, pass: admin)
* **Immediately go to settings/users and change password!**
* Go to settings/LLM and set up your llm preset by clicking `New preset`
* Change setting and choose your .gguf file
* Save changes by clicking `Save`
* Press `Start` to start llama.cpp server
  
</details>

<details>
  
<summary> <b>For Ollama backend</b> </summary>

* Download latest release
* Unpack it into favorite folder
* open start.bat if you are on **Windows**
* open start.sh (`run ./start.sh`) if you are on **linux**
* it will automatically:
  * Build venv
  * Install dependencies
  * Run web server
* Open 127.0.0.1:8000 (by default)
* Log into admin account (login: admin, pass: admin)
* **Immediately go to settings/users and change password!**
* Go to settings/LLM and set up your llm preset by clicking `New preset`
* Change `Backend provider` to `ollama API`
* Put ollama host and port
* click ☰ and select AI model you need
* Save changes by clicking `Save`

</details>

<details>
  
<summary> <b>For OpenAI-compatible remote</b> </summary>

* Download latest release
* Unpack it into favorite folder
* open start.bat if you are on **Windows**
* open start.sh (`run ./start.sh`) if you are on **linux**
* it will automatically:
  * Build venv
  * Install dependencies
  * Run web server
* Open 127.0.0.1:8000 (by default)
* Log into admin account (login: admin, pass: admin)
* **Immediately go to settings/users and change password!**
* Go to settings/LLM and set up your llm preset by clicking `New preset`
* Change `Backend provider` to `openAI-compatible API`
* Put your provider's domain and api key
* click ☰ and select AI model you need
* Save changes by clicking `Save`

</details>

### Updating
* Go to `settings/updates & credits` and press `Check for updates`. It will automatically search for updates and install them automatically.


## Stack:
* Python 3.12+
* FastAPI
* Uvicorn
* trafilatura
* python-multipart
* ddgs
* cryptography
* HTML/CSS/JS
* FluentIcons WebFont 
