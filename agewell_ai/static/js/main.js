function speakTamil(text) {
  if (!("speechSynthesis" in window)) {
    alert("Speech synthesis is not supported in this browser.");
    return;
  }
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = "ta-IN"; utter.rate = 0.92; utter.volume = 1;
  const voices = window.speechSynthesis.getVoices();
  utter.voice = voices.find(v => v.lang && v.lang.toLowerCase().startsWith("ta")) ||
                voices.find(v => v.lang && v.lang.toLowerCase().startsWith("en-in")) ||
                voices.find(v => v.lang && v.lang.toLowerCase().startsWith("en")) || null;
  if (window.speechSynthesis.paused) window.speechSynthesis.resume();
  String(text).split(/(?<=[.!?।])\s+/).filter(Boolean).forEach(part=>{const u2=new SpeechSynthesisUtterance(part);u2.lang=utter.lang;u2.rate=utter.rate;u2.volume=1;u2.voice=utter.voice;window.speechSynthesis.speak(u2);});
}

function startSpeechInput(targetInputId, lang = "ta-IN") {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    alert("Voice input is not supported in this browser. Please use Chrome or Edge.");
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = lang;
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  const inputEl = document.getElementById(targetInputId);
  recognition.onresult = (event) => {
    const transcript = event.results[0][0].transcript;
    if (inputEl) inputEl.value = transcript;
  };
  recognition.onerror = () => alert("Could not hear clearly. Please try again.");
  recognition.start();
}

async function sendCompanionMessage() {
  const input = document.getElementById("companionInput");
  const chatBox = document.getElementById("chatBox");
  const message = input.value.trim();
  if (!message) return;

  const userDiv = document.createElement("div");
  userDiv.className = "bubble bubble-user";
  userDiv.textContent = message;
  chatBox.appendChild(userDiv);
  chatBox.scrollTop = chatBox.scrollHeight;
  input.value = "";

  try {
    const res = await fetch("/api/companion/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    const data = await res.json();
    const reply = data.reply || data.error || "Error";

    const botDiv = document.createElement("div");
    botDiv.className = "bubble bubble-model";
    botDiv.textContent = reply;
    chatBox.appendChild(botDiv);
    chatBox.scrollTop = chatBox.scrollHeight;
    speakTamil(reply);
  } catch (err) {
    alert("Network error while reaching AgeWell AI.");
  }
}

function requestReminderNotification() {
  if ("Notification" in window && Notification.permission !== "granted") {
    Notification.requestPermission();
  }
}

function startBreathingExercise() {
  const circle = document.getElementById("breathingCircle");
  if (!circle) return;
  let step = 0;
  const phases = [
    { text: "மூச்சை இழுக்கவும்...", expand: true },
    { text: "நிறுத்தவும்...", expand: true },
    { text: "மெதுவாக விடவும்...", expand: false },
  ];
  const run = () => {
    const p = phases[step % phases.length];
    circle.textContent = p.text;
    circle.classList.toggle("expand", p.expand);
    step++;
  };
  run();
  if (window._breathingTimer) clearInterval(window._breathingTimer);
  window._breathingTimer = setInterval(run, 4000);
}


// ---- Voice-first (judge feedback): AI speaks first, then listens. No buttons. ----
function speakThenListen(text, onTranscript, statusEl) {
  const setStatus = (s) => { if (statusEl) statusEl.textContent = s; };
  const listen = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { recordAndTranscribe(onTranscript, setStatus); return; }
    const rec = new SR(); rec.lang = "ta-IN"; rec.interimResults = false;
    setStatus("🎤 கேட்டுட்டு இருக்கேன்... சொல்லுங்க மா/பா");
    document.body.classList.add("listening");
    rec.onresult = (e) => { document.body.classList.remove("listening"); onTranscript(e.results[0][0].transcript); };
    rec.onerror = () => { document.body.classList.remove("listening"); recordAndTranscribe(onTranscript, setStatus); };
    rec.onend = () => document.body.classList.remove("listening");
    try { rec.start(); } catch(e) {}
  };
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text); u.lang = "ta-IN"; u.rate = 0.92; u.volume = 1;
    const vs = window.speechSynthesis.getVoices();
    u.voice = vs.find(v => v.lang && v.lang.toLowerCase().startsWith("ta")) ||
              vs.find(v => v.lang && v.lang.toLowerCase().startsWith("en")) || null;
    setStatus("🔊 " + text);
    u.onend = listen; u.onerror = listen;
    window.speechSynthesis.speak(u);
    setTimeout(() => { if (!window.speechSynthesis.speaking && !document.body.classList.contains("listening")) listen(); }, 2500);
  } else listen();
}
function autoGreet(text, onTranscript, statusEl) {
  if (window._greeted) return; window._greeted = true;
  let started = false;
  const go = () => { if (started) return; started = true; speakThenListen(text, onTranscript, statusEl); };
  setTimeout(go, 800);
}


// Fallback for phones without speech recognition (e.g. iPhone Safari):
// record audio, send to Gemini for Tamil transcription.
async function recordAndTranscribe(onTranscript, setStatus) {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const rec = new MediaRecorder(stream); const chunks = [];
    rec.ondataavailable = (e) => chunks.push(e.data);
    rec.onstop = async () => {
      stream.getTracks().forEach(tr => tr.stop());
      document.body.classList.remove("listening");
      setStatus("கொஞ்சம் wait பண்ணுங்க மா/பா...");
      const fd = new FormData();
      fd.append("audio", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "voice.webm");
      try {
        const res = await fetch("/api/transcribe", { method: "POST", body: fd });
        const data = await res.json();
        if (data.text) onTranscript(data.text);
        else setStatus("சரியா கேட்கல மா/பா, periya mic ah thottu thiripi sollunga");
      } catch(e) { setStatus("Sorry மா/பா, thiripi try pannunga"); }
    };
    document.body.classList.add("listening");
    setStatus("🎤 கேட்டுட்டு இருக்கேன்... சொல்லுங்க மா/பா (5 seconds)");
    rec.start(); setTimeout(() => { if (rec.state !== "inactive") rec.stop(); }, 5000);
  } catch(e) { setStatus("Mic permission Allow pannunga maa/paa"); }
}


// Reminder time alert: check every 20s, speak + notify when due.
async function checkDueReminders(){
  try{
    const res=await fetch("/api/reminders/due"); if(!res.ok) return;
    const data=await res.json();
    (data.due||[]).forEach(r=>{
      speakTamil("மா/பா, reminder time வந்துருச்சு: "+r.title);
      if("Notification" in window && Notification.permission==="granted")
        new Notification("AgeWell AI Reminder",{body:r.title});
    });
  }catch(e){}
}
setInterval(checkDueReminders,20000); setTimeout(checkDueReminders,3000);
