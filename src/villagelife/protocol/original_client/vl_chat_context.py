"""V4.12.35: single-pass language, intent and delivered-turn context."""
import re
from collections import Counter
from . import vl_chat_multilingual as old
from . import vl_chat_conversation as base
LANGS=tuple(old.HINTS)
norm=old.norm
def clean(s):
    return norm(s).strip(" !?.,:;¿¡")
def words(s): return set(re.findall(r"[\w']+",norm(s)))
def pat(s): return old.pattern(s)
def split(s): return tuple(s.split("|"))
# Strong conversational cues, including informal and unaccented spelling.
EXTRA={
'en':"sup|wyd|hru|what's up|how are you|i'm|im|don't|doesn't|could|would|should|wanna|gonna|yep|nope|anyone|everybody|something|nothing|someone|tell me|do you|can you|i feel|i like|i love|i hate|good morning|good night",
'pl':"siemka|siema|czesc|hejka|elo|co tam|jak leci|jak sie masz|co robisz|jak masz|gdzie mieszkasz|skad jestes|ile masz|chcialbym|chcialabym|chcesz|mowisz|piszesz|wiesz|ktory|ktora|ktore|dlaczego|poniewaz|jestes|jestem|mam|masz|mamy|lubisz|lubie|uwielbiam|nwm|dzk|dziekuje|spoko|zajebiscie|dziala|fajny|fajna|dzisiaj|osadnicy|wioske|wioski|slucham|ogladam|gralem|gralam|zrobilem|zrobilam|naprawde|smutno|szkola|piosenka|muzyki|serio|dobra|przeciez",
'es':"buenos dias|buenas tardes|como estas|que haces|como te llamas|de donde eres|cuantos anos|me gusta|te gusta|me encanta|estoy|tengo|tienes|quieres|quiero|puedes|puedo|hablemos|joder|vale|guay|gracias|hola|oye|pues|porque|como estas|como te va|he aprobado|me aburro|estoy jugando|tambien|ahora|bien|chaval",
'fr':"comment ca va|ca va|tu fais quoi|comment tu t'appelles|quel age|d'ou viens tu|j'aime|j'adore|tu aimes|je suis|j'ai|c'est|t'es|t'as|qu'est-ce|est-ce|salut|bonjour|coucou|merci|beaucoup|ce|cette|ces|bizarre|est bizarre|franchement|vraiment|pourquoi|aujourd'hui|mdr|ptdr|jsp|tkt|grave",
'de':"wie geht's|wie geht es|was machst du|wie heisst du|wie alt bist du|woher kommst du|ich bin|ich habe|ich mag|magst du|ich liebe|findest du|mochtest du|kannst du|hallo|danke|tschuss|bitte|wirklich|heute|eigentlich|gerade|keine ahnung|uberhaupt",
'it':"come stai|che fai|come ti chiami|quanti anni|di dove sei|mi piace|ti piace|adoro|io sono|ho fatto|vorrei|voglio|puoi|posso|ciao|grazie|prego|allora|davvero|ragazzi|gioco a|mi annoio|mi sono|ho passato|sono stanco|sono triste|raga|boh|oggi|perche|anche|molto",
'tr':"nasilsin|ne yapiyorsun|adin ne|kac yasindasin|nerelisin|seviyorum|sever misin|istiyorum|bilmiyorum|merhaba|selam|tesekkur|tesekkurler|sagol|kanka|aynen|harbi|cok|bugun|guzel|degil|simdi|gercekten|lutfen|yorgunum|uzgunum|sikildim",
'ru':"как дела|что делаешь|как тебя зовут|сколько тебе лет|откуда ты|мне нравится|тебе нравится|я люблю|я хочу|я не знаю|привет|спасибо|пожалуйста|сегодня|почему|сейчас|правда|вообще|очень|круто",
'pt-br':"e ai|tudo bem|como voce ta|qual seu nome|quantos anos voce tem|de onde voce e|eu gosto|voce gosta|eu adoro|to com|to fazendo|voce|voces|beleza|legal|valeu|cara|mano|pra|pprt|vdd|passei na prova|estou triste|estou cansado|adoro|obrigado|obrigada|hoje|tambem|muito",
'pt-pt':"ola|boas|tudo bem|como estas|o que estas a fazer|como te chamas|quantos anos tens|de onde es|eu gosto|gostas de|eu adoro|estou a|fixe|bue|porreiro|se calhar|pois|passei no exame|estou triste|estou cansado|adoro|obrigado|obrigada|hoje|tambem|muito"}
GROUP=lambda l: 'pt' if l.startswith('pt-') else l
LEX={l:set(norm(x) for x in (old.HINTS[l]+'|'+EXTRA[l]).split('|')) for l in LANGS}
# A term shared by multiple languages cannot supply strong evidence.
FREQ=Counter(x for g in set(map(GROUP,LANGS)) for x in set().union(*(LEX[l] for l in LANGS if GROUP(l)==g)))
LEX_PAT={l:pat('|'.join(sorted(v,key=len,reverse=True))) for l,v in LEX.items()}
NEUTRAL=set("xd xdd xddd lol lmao lmaooo omg gg ok okay bro bruh real fr ngl meme ariana grande minecraft roblox spotify tiktok pizza anime fortnite sims".split())
DIALECT={l:pat(s) for l,s in {
'pt-br':"voce|voces|ce|to|ta|pra|mano|valeu|cachorro|legal|pprt|e ai|kkk|qual seu nome|voce gosta",
'pt-pt':"fixe|bue|estas|tens|vais|a fazer|a jogar|se calhar|teu|tua|que seca|cao|porreiro|como te chamas|gostas de|desporto"}.items()}
def detect(text,mem):
    if mem.get('forced'): return mem['forced']
    last=mem.get('lang','en')
    s=clean(text)
    if not s or s in NEUTRAL: return last
    if old.LAUGH.fullmatch(s):
        if re.fullmatch(r'k{3,}',s):return 'pt-br'
        if re.fullmatch(r'(?:ja){2,}j?',s):return 'es'
        if re.fullmatch(r'pt?mdr+|mdr+|ptdr+',s):return 'fr'
        if re.search(r'[а-яё]',s):return 'ru'
        return last
    if re.search(r'[а-яё]',s):return 'ru'
    scores={}
    for l in LANGS:
        hits={x.group() for x in LEX_PAT[l].finditer(s)}
        score=sum((5 if ' ' in x else 2.5)/FREQ[x] for x in hits if x not in NEUTRAL)
        # Exact greeting or unique whole expression has strong evidence. Do not count
        # broad topic matches repeatedly, and do not let an English product name vote.
        if s in LEX[l] and FREQ[s]==1 and s not in NEUTRAL:score+=4
        if l in old.ROWS:
            for k in ('howare','sad','stress','tired','bored','celebrate','health'):
                q=old.ROWS[l][k][0]
                hit=q.search(s) if q else None
                if hit and ' ' in hit.group(): score+=1.2
        if old.NOT_FUNNY[l].search(s) or old.CRISIS[l].search(s):score+=6
        scores[l]=score
    for l,rx in {'pl':r'[ąćęłńóśźż]','de':r'[äöüß]','es':r'[ñ¿¡]','tr':r'[ğışİ]','fr':r'[œ]','pt-br':r'[ãõ]','pt-pt':r'[ãõ]'}.items():
        if re.search(rx,text):scores[l]+=2.5
    for l,q in DIALECT.items():
        if q.search(s):scores[l]+=2
    if re.search(r'\bhola\b',s):scores['es']+=5
    if re.search(r'\b(ola|boas|como te chamas)\b',s):scores['pt-pt']+=3
    if re.search(r'\b\w+(?:iyorum|uyorum|iyorsun|uyorsun)\b',s):scores['tr']+=5
    best=max(scores,key=scores.get)
    if scores[best]<1.5:return last
    if best.startswith('pt-') and abs(scores['pt-br']-scores['pt-pt'])<1.6:
        return last if last.startswith('pt-') else 'pt-br'
    if best!=last and scores[best]-scores.get(last,0)<1.6:return last
    return best
# Fields: introduction/name, AI identity, age, origin, activity, clarification,
# preference response, negative preference, answer-to-question acknowledgement, yes/no,
# uncertain factual question, continuation, request for joke, correction.
PACK={
'en':("I'm {name}!|You can call me {name}.","I'm an offline NPC, not another player.","I don't have a real age; I'm a game character.","I'm from the local Village Life community, not a real town.","Just hanging out in the village.|I'm here chatting with you.","What do you mean?|Could you explain that a bit?","What do you like about it?|What makes that your favourite?","Fair enough.|Not everyone's cup of tea.","Oh, gotcha!|Nice, I see.|Ahh okay.","Got it.|Fair enough.|Alright!","I don't know that for sure.|I don't have a reliable answer for that.","What part do you want to talk about?|Tell me more.","Why did the scarecrow win an award? He was outstanding in his field.|What do you call a fake noodle? An impasta.","Ah, my bad. Thanks for correcting me."),
'pl':("Mam na imię {name}!|Mów mi {name}.","Jestem botem NPC w trybie offline, nie innym graczem.","Nie mam prawdziwego wieku, jestem postacią z gry.","Jestem z lokalnej społeczności Village Life, nie z prawdziwego miasta.","Siedzę w wiosce i gadam z Tobą.|Chilluję na czacie.","Co dokładnie masz na myśli?|Możesz doprecyzować?","Co Ci się w tym najbardziej podoba?|Co sprawia, że to lubisz?","Spoko, nie każdemu podchodzi.|Rozumiem.","Aaa, rozumiem!|Okej, czaję.|No i git.","Okej!|Rozumiem.|Jasne.","Nie znam pewnej odpowiedzi.|Tego akurat nie wiem.","O czym dokładnie chcesz pogadać?|Opowiedz coś więcej.","Co mówi ściana do ściany? Spotkamy się w rogu.|Co robi informatyk na plaży? Szuka sieci.","Aaa, mój błąd. Dzięki za poprawkę."),
'es':("Me llamo {name}!","Soy un NPC local, no otro jugador.","No tengo una edad real.","Soy de la comunidad local del juego.","Aquí charlando en la aldea.","A qué te refieres?|Me lo explicas?","Qué te gusta de eso?","Vale, cada quien tiene sus gustos.","Ah, entiendo!|Vale, genial.","Entendido.|Vale.","No lo sé con certeza.","De qué parte quieres hablar?","Qué le dice una pared a otra? Nos vemos en la esquina.","Ah, perdón, gracias por corregirme."),
'fr':("Moi, c'est {name}!","Je suis un PNJ local, pas un vrai joueur.","Je n'ai pas d'âge réel.","Je viens de la communauté locale du jeu.","Je papote au village.","Tu veux dire quoi?|Tu peux préciser?","Qu'est-ce qui te plaît là-dedans?","Chacun ses goûts.","Ah je vois!|D'accord.","Compris.|Ça marche.","Je ne le sais pas avec certitude.","Tu veux parler de quel aspect?","Que dit un mur à un autre mur? On se retrouve au coin.","Ah, désolé, merci de me corriger."),
'de':("Ich heiße {name}!","Ich bin ein lokaler NPC, kein anderer Spieler.","Ich habe kein echtes Alter.","Ich komme aus der lokalen Spielgemeinschaft.","Ich chatte gerade im Dorf.","Wie meinst du das?|Kannst du das genauer sagen?","Was gefällt dir daran?","Verstehe, nicht jeder mag das.","Ach so!|Alles klar.","Verstanden.|Okay.","Das weiß ich nicht sicher.","Worüber genau möchtest du reden?","Was sagt eine Wand zur anderen? Wir treffen uns an der Ecke.","Ach, mein Fehler. Danke für die Korrektur."),
'it':("Mi chiamo {name}!","Sono un NPC locale, non un altro giocatore.","Non ho una vera età.","Vengo dalla comunità locale del gioco.","Sto chiacchierando nel villaggio.","In che senso?|Puoi spiegarti meglio?","Cosa ti piace di questo?","Ci sta, ognuno ha i suoi gusti.","Ah, capito!|Chiaro.","Va bene.|Capito.","Non lo so con certezza.","Di quale parte vuoi parlare?","Cosa dice un muro all'altro? Ci vediamo all'angolo.","Ah, errore mio. Grazie per la correzione."),
'tr':("Benim adım {name}!","Ben yerel bir NPC'yim, gerçek bir oyuncu değilim.","Gerçek bir yaşım yok.","Oyunun yerel topluluğundanım.","Köyde sohbet ediyorum.","Ne demek istiyorsun?|Biraz açar mısın?","Bunun en çok nesini seviyorsun?","Anladım, herkesin zevki farklı.","Ha, anladım!|Tamamdır.","Anladım.|Tamam.","Bunu kesin olarak bilmiyorum.","Tam olarak neyi konuşalım?","Duvar diğer duvara ne demiş? Köşede buluşalım.","Aa, benim hatam. Düzelttiğin için sağ ol."),
'ru':("Меня зовут {name}!","Я местный NPC, а не другой игрок.","У меня нет настоящего возраста.","Я из местного сообщества игры.","Общаюсь в деревне.","Что ты имеешь в виду?|Можешь пояснить?","Что тебе в этом нравится?","Понимаю, вкусы у всех разные.","А, понятно!|Ясно.","Понял.|Хорошо.","Я не знаю точно.","О чём именно хочешь поговорить?","Что сказала одна стена другой? Встретимся на углу.","А, моя ошибка. Спасибо за поправку."),
'pt-br':("Meu nome é {name}!","Sou um NPC local, não outro jogador.","Não tenho uma idade real.","Sou da comunidade local do jogo.","Tô conversando na vila.","Como assim?|Pode explicar melhor?","O que você mais gosta nisso?","Tranquilo, cada um tem seu gosto.","Ahh, saquei!|Entendi.","Beleza.|Entendido.","Não sei isso com certeza.","Qual parte você quer conversar sobre?","O que uma parede disse pra outra? A gente se encontra na esquina.","Ah, foi mal. Valeu pela correção."),
'pt-pt':("Chamo-me {name}!","Sou um NPC local, não outro jogador.","Não tenho uma idade real.","Sou da comunidade local do jogo.","Estou a conversar na aldeia.","Como assim?|Podes explicar melhor?","De que gostas mais nisso?","Percebo, cada um tem os seus gostos.","Ah, percebi!|Já entendi.","Está bem.|Percebi.","Não sei isso ao certo.","De que parte queres falar?","O que disse uma parede à outra? Encontramo-nos na esquina.","Ah, erro meu. Obrigado pela correção.")
}
# Explicit question patterns, translated. Short tokens are whole utterances.
DIRECT={
'en':("your name|what are you called","are you a bot|are you a human|are you real|who are you|are you an npc","how old are you|your age","where are you from|where do you live","what are you doing|wyd","tell me a joke|make me laugh","no i mean|i meant|that's not what i meant"),
'pl':("jak masz na imie|twoje imie|jak sie nazywasz","jestes botem|czy jestes botem|kim jestes|jestes npc|jestes czlowiekiem","ile masz lat|twoj wiek","skad jestes|gdzie mieszkasz","co robisz|co porabiasz","opowiedz zart|powiedz zart|rozsmiesz mnie|opowiedz dowcip","nie o to chodzi|chodzilo mi o|mialem na mysli|mialam na mysli"),
'es':("como te llamas|tu nombre","eres un bot|eres humano|quien eres","cuantos anos tienes|tu edad","de donde eres|donde vives","que haces|que estas haciendo","cuenta un chiste|hazme reir","no me referia a eso|quise decir"),
'fr':("comment tu t'appelles|ton nom|tu t'appelles comment","tu es un bot|t'es un bot|qui es tu","quel age|tu as quel age","d'ou viens tu|tu viens d'ou|ou habites tu","tu fais quoi|que fais tu","raconte une blague|fais moi rire","je voulais dire|c'est pas ca"),
'de':("wie heisst du|dein name","bist du ein bot|wer bist du","wie alt bist du|dein alter","woher kommst du|wo wohnst du","was machst du","erzahl einen witz|bring mich zum lachen","ich meinte|das meine ich nicht"),
'it':("come ti chiami|il tuo nome","sei un bot|chi sei","quanti anni hai|la tua eta","di dove sei|dove vivi","che fai|cosa fai","racconta una barzelletta|fammi ridere","volevo dire|non intendevo"),
'tr':("adin ne|ismin ne","bot musun|sen kimsin","kac yasindasin|yasin kac","nerelisin|nerede yasiyorsun","ne yapiyorsun","fikra anlat|beni guldur","demek istedigim|onu demedim"),
'ru':("как тебя зовут|твое имя","ты бот|кто ты","сколько тебе лет|твой возраст","откуда ты|где живешь","что делаешь","расскажи анекдот|расскажи шутку","я имел в виду|я имела в виду"),
'pt-br':("qual seu nome|qual e o seu nome|como voce se chama","voce e um bot|quem e voce","quantos anos voce tem|sua idade","de onde voce e|onde voce mora","o que voce ta fazendo|o que voce esta fazendo","conta uma piada|me faz rir","eu quis dizer|nao foi isso"),
'pt-pt':("como te chamas|qual e o teu nome","es um bot|quem es tu","quantos anos tens|a tua idade","de onde es|onde moras","o que estas a fazer","conta uma piada|faz me rir","queria dizer|nao era isso")}
DP={l:tuple(pat(x) for x in v) for l,v in DIRECT.items()}
QSTART={l:pat(s) for l,s in {
'en':"what|where|when|who|why|which|how|can you|could you|do you|are you|is it|does|did you|would you",
'pl':"co|gdzie|kiedy|kto|dlaczego|ktory|ktora|ile|jak|czy|mozesz|powiedz",
'es':"que|donde|cuando|quien|por que|como|cuanto|puedes|te gusta",
'fr':"quoi|ou|quand|qui|pourquoi|comment|quel|quelle|combien|est ce|tu peux",
'de':"was|wo|wann|wer|warum|wie|welche|kannst du|magst du",
'it':"cosa|dove|quando|chi|perche|come|quanto|puoi|ti piace",
'tr':"ne|nerede|ne zaman|kim|neden|nasil|kac",
'ru':"что|где|когда|кто|почему|как|сколько",
'pt-br':"o que|onde|quando|quem|por que|como|quanto|voce gosta",
'pt-pt':"o que|onde|quando|quem|porque|como|quanto|gostas"}.items()}
PREFS={l:pat(s) for l,s in {
'en':"i like|i love|i enjoy|i prefer|my favourite|my favorite|i hate|i don't like",
'pl':"lubie|uwielbiam|wole|moj ulubiony|moja ulubiona|nie lubie|nienawidze",
'es':"me gusta|me encanta|prefiero|odio|no me gusta",
'fr':"j'aime|j'adore|je prefere|je deteste|je n'aime pas",
'de':"ich mag|ich liebe|ich bevorzuge|ich hasse|ich mag nicht",
'it':"mi piace|adoro|preferisco|odio|non mi piace",
'tr':"seviyorum|tercih ediyorum|nefret ediyorum|sevmiyorum",
'ru':"мне нравится|я люблю|я предпочитаю|ненавижу|не нравится",
'pt-br':"eu gosto|gosto de|eu adoro|prefiro|odeio|nao gosto",
'pt-pt':"eu gosto|gosto de|eu adoro|prefiro|odeio|nao gosto"}.items()}
NEG_PREF=pat("i hate|i don't like|nie lubie|nienawidze|odio|no me gusta|je deteste|je n'aime pas|ich hasse|ich mag nicht|non mi piace|nefret ediyorum|sevmiyorum|ненавижу|не нравится|odeio|nao gosto")
# Only actual, specific emotional evidence qualifies. Avoid 'crying with laughter'
# being mistaken for distress, and don't classify every mention of 'stress' as personal.
SERIOUS_KEYS=('sad','stress','bad_exam','health','tired')
SOCIAL=('bye','thanks','apology','compliment','howare','greet','agree','disagree','uncertain','confused')
TOPIC_KEYS=tuple(k for k in base.DATA if k in base.TOPICAL and k not in ('opinion','preference','uncertain','health','relationships'))+('relationships',)
def row(lang,k):
    if lang in old.ROWS:
        return old.ROWS[lang].get(k)
    if k in base.DATA:
        r=base.DATA[k];i=0 if lang=='en' else 1
        return r[i],r[2+i],r[4+i]
def match(lang,k,s):
    r=row(lang,k)
    return r[0].search(s) if r and r[0] else None
def topic_for(s,lang):
    keys=old.TOPIC_ORDER if lang in old.ROWS else TOPIC_KEYS
    matches=[]
    for k in keys:
        if k in ('preference','opinion'):continue
        h=match(lang,k,s)
        if h:
            token=h.group()
            # Terms such as 'positions', 'pov', 'film', 'chat' can be ordinary words.
            if k=='ariana' and token in ('positions','pov','into you','yes, and','my everything') and not re.search(r'ariana|song|album|piosenk|muzyk',s):continue
            if lang=='fr' and k=='pets' and token=='chat' and re.search(r'\b(global|du jeu|en ligne|ce chat|le chat)\b',s):continue
            score=len(token)+ (9 if k in ('ariana','gems','resources','building','dating','baby','woodland','riverside','mountains') else 0)
            matches.append((score,k))
    return max(matches,default=(0,'unknown'))[1]
def plan(text,topic,mem,expanded,extra):
    s=clean(text); l=detect(text,mem)
    command=re.fullmatch(r'/lang\s+(en|pl|es|fr|de|it|tr|ru|pt-br|pt-pt|auto)',s)
    if command:
        if command[1]=='auto':mem.pop('forced',None)
        else:mem['forced']=command[1];l=command[1]
        return l,'language','unknown',None
    if old.CRISIS[l].search(s):return l,'crisis','unknown',None
    if old.NOT_FUNNY[l].search(s):return l,'negative','unknown',None
    for i,k in enumerate(('name','identity','age','origin','activity','tell_joke','correction')):
        if DP[l][i].search(s):return l,k,'unknown',None
    humorous=bool(old.HUMOR[l].search(s) or re.search(r'\b(crying (with|from) laughter|crying laughing|placze ze smiechu)\b',s))
    for k in SERIOUS_KEYS:
        if match(l,k,s) and not (k=='sad' and humorous):return l,k,'unknown',None
    for k in ('celebrate','married_news','birthday','happy'):
        if match(l,k,s):return l,k,'unknown',None
    # Match a substantive topic first; laughter suffix doesn't replace a question.
    subject=topic_for(s,l)
    named=None
    for key in (topic,mem.get('named')):
        data=expanded.get(key) or extra.get(key)
        if data and re.search(r'(?<!\w)'+re.escape(norm(data[1]))+r'(?!\w)',s):
            named=key;break
    question='?' in text or bool(QSTART[l].match(s))
    follow=bool(old.FOLLOW_MULTI.fullmatch(s) or base.FOLLOW.fullmatch(s))
    if s in RECIPROCAL[l]:return l,'reciprocal',mem.get('subject','unknown'),mem.get('named')
    if question and follow and mem.get('subject') not in (None,'unknown'):
        return l,'follow',mem['subject'],mem.get('named')
    if question and LIKE_Q[l].search(s):return l,'ask_preference',subject,named
    if question and FAV_Q[l].search(s) and mem.get('subject')=='ariana' and subject in ('unknown','music','ariana'):
        return l,'question','ariana',mem.get('named')
    if question and (subject!='unknown' or named):
        return l,'question',subject,named
    if question and not any(match(l,k,s) for k in ('howare','confused','greet')):
        return l,'question','unknown',None
    if l=='pl' and s in ('hejka','siemka','siemanko','czesc','elo'):return l,'greet','unknown',None
    for k in SOCIAL:
        h=match(l,k,s)
        if h and (h.group()==s or k in ('howare','confused','compliment') or (k in ('thanks','bye','apology') and subject=='unknown' and len(s.split())<=5)):
            return l,k,subject,named
    if PREFS[l].search(s):
        return l,'negative_pref' if NEG_PREF.search(s) else 'pref',subject,named
    q=mem.get('delivered_question')
    if q and q[0]==l and mem.get('player_turn',0)-q[2]<=1 and len(s.split())<=6 and (subject==q[1] or subject=='unknown') and not old.LAUGH.fullmatch(s):
        return l,'answer',q[1],q[3]
    if subject!='unknown' or named:return l,'topic',subject,named
    if old.LAUGH.search(s) or humorous or (match(l,'laugh',s) and len(s.split())<=4):return l,'laugh','unknown',None
    if old.SURPRISE.fullmatch(s):return l,'surprise','unknown',None
    if match(l,'bored',s):return l,'bored','unknown',None
    # Context is only derived from questions that actually reached the player.
    q=mem.get('delivered_question')
    if q and q[0]==l and mem.get('player_turn',0)-q[2]<=2 and len(s.split())<=12:
        return l,'answer',q[1],q[3]
    if follow:return l,'follow',mem.get('subject','unknown'),mem.get('named')
    return l,'unknown','unknown',None
def choose(rng,seq):return rng.choice(tuple(seq))
def text_pack(l,i,rng,name):return choose(rng,split(PACK[l][i])).format(name=name)
def note_delivery(session,msg):
    mem=session.get('conversation_v35',{})
    item=mem.get('question_map',{}).pop(msg,None)
    if item:mem['delivered_question']=item
def reply(text,topic,record,name,rng,session,index,legacy_answer,expanded,specific,extra):
    mem=session.setdefault('conversation_v35',{})
    s=clean(text)
    turn=session.get('seq')
    if turn!=mem.get('turn'):
        mem['player_turn']=mem.get('player_turn',0)+1
        l,k,subject,named=plan(text,topic,mem,expanded,extra)
        mem.update(turn=turn,lang=l,intent=k,current_subject=subject,current_named=named)
        if subject!='unknown' or named:mem.update(subject=subject,named=named)
        elif k in ('topic','question','pref','negative_pref','unknown','correction'):
            mem.pop('named',None);mem.pop('subject',None)
        mem.pop('delivered_question',None)
    l,k,subject,named=(mem[x] for x in ('lang','intent','current_subject','current_named'))
    qmap=mem.setdefault('question_map',{})
    # Bound bookkeeping, no state changes during candidate retries.
    if len(qmap)>32:qmap.clear()
    def render():
        if k=='language':return old.LANG_CONFIRM[l],''
        if k=='crisis':return old.CRISIS_REPLY[l],''
        if k=='negative':return choose(rng,old.NEG_REPLY[l]),''
        if k in ('name','identity','age','origin','activity','tell_joke','correction'):
            return text_pack(l,{'name':0,'identity':1,'age':2,'origin':3,'activity':4,'tell_joke':12,'correction':13}[k],rng,name),''
        if record and 'level' in record and 'people' in record and old.STATS_PATTERN[l].search(s):
            return old.STATS_FMT[l].format(level=record['level'],count=len(record['people'])),''
        if k=='question' or k=='follow':
            if subject=='ariana' and FAV_Q[l].search(s):
                song=choose(rng,('Into You','No Tears Left to Cry','pov','God Is a Woman',"we can\'t be friends",'One Last Time','7 rings'))
                return FAV_REPLY[l].format(song=song),''
            if l=='en' and named:
                for rx,answer in specific.get(named,()):
                    if rx.search(s):return answer,''
                data=expanded.get(named)
                if data and (k=='follow' or re.search(r'\b(who is|what is|tell me about|fact|trivia)\b',s)):
                    if data[2]:return choose(rng,data[2]),''
                data=extra.get(named)
                if data and data[2] and re.search(r'\b(who is|what is|tell me about|fact|trivia)\b',s):return data[2],''
            return text_pack(l,10 if k=='question' else 11,rng,name),''
        if k=='ask_preference':
            return choose(rng,LIKE_REPLY[l]), (choose(rng,row(l,subject)[2]) if index==0 and row(l,subject) and row(l,subject)[2] else '')
        if k=='reciprocal':
            r=row(l,subject)
            if r and r[1] and subject not in ('unknown','preference'):return choose(rng,r[1]).format(name=name),''
            r=row(l,'howare')
            return choose(rng,r[1]).format(name=name),''
        if k=='answer':return text_pack(l,8,rng,name),''
        if k=='negative_pref':return text_pack(l,7,rng,name),''
        if k=='pref':
            # Ask about the actual subject, not another unrelated random topic.
            r=row(l,subject)
            if index==0 and r and r[2]:return text_pack(l,8,rng,name),choose(rng,r[2])
            return (text_pack(l,8,rng,name),text_pack(l,6,rng,name) if index==0 else '')
        if k=='unknown':return text_pack(l,5,rng,name),''
        if k=='surprise':return choose(rng,old.SHORT[l]['surprise']),''
        if k=='laugh':return choose(rng,old.SHORT[l]['laugh']),''
        if k in ('agree','disagree'):
            return text_pack(l,9,rng,name),''
        r=row(l,subject if k=='topic' else k)
        if not r:return text_pack(l,5,rng,name),''
        _,answers,questions=r
        short=old.SHORT[l].get(k,())
        if short and k in ('celebrate','uncertain') and rng.random()<.45:return choose(rng,short),''
        a=choose(rng,answers).format(name=name)
        # No random laughter or arbitrary slang appended to serious or neutral answers.
        q=choose(rng,questions) if index==0 and questions and rng.random()<.70 else ''
        return a,q
    recent=session.get('recent',())
    for attempt in range(20):
        a,q=render()
        if q and q==mem.get('last_question'):q=''
        if q and a and a[-1] not in '.!?…':a+='.'
        answer=old.compose(a,q)
        if norm(answer) not in {norm(x) for x in recent}:break
    if q and answer.endswith(q):
        qmap[answer]=(l,subject,mem['player_turn'],named)
        mem['last_question']=q
    return answer

LIKE_Q={l:pat(v) for l,v in {
'en':"do you like|do you love|are you a fan of|do you enjoy",
'pl':"czy lubisz|lubisz|czy uwielbiasz|czy jestes fanem",
'es':"te gusta|te encanta|eres fan de",
'fr':"tu aimes|t'aimes|tu adores|est ce que tu aimes",
'de':"magst du|liebst du|bist du fan",
'it':"ti piace|ti piacciono|sei fan",
'tr':"sever misin|seviyor musun",
'ru':"тебе нравится|ты любишь|ты фанат",
'pt-br':"voce gosta|voce curte|tu gosta",
'pt-pt':"gostas de|tu gostas|es fa"}.items()}
LIKE_REPLY={l:split(v) for l,v in {
'en':"I like the idea!|Yeah, I can see the appeal.|I'd be up for talking about it.",
'pl':"Tak, brzmi fajnie!|Rozumiem, czemu można to lubić.|Chętnie o tym pogadam.",
'es':"Sí, me parece interesante.|Entiendo el atractivo.|Me apetece hablar de eso.",
'fr':"Oui, ça me plaît bien.|Je comprends ce qui plaît là-dedans.|On peut en parler.",
'de':"Ja, das klingt interessant.|Ich verstehe den Reiz.|Darüber können wir gerne reden.",
'it':"Sì, mi sembra interessante.|Capisco il fascino.|Ne parlo volentieri.",
'tr':"Evet, ilginç geliyor.|Neden sevildiğini anlıyorum.|Bu konuda sohbet edebiliriz.",
'ru':"Да, звучит интересно.|Понимаю, чем это нравится.|Можем об этом поговорить.",
'pt-br':"Sim, acho interessante!|Entendo por que você curte.|Bora falar disso.",
'pt-pt':"Sim, parece-me interessante.|Percebo o encanto.|Podemos falar disso."}.items()}

RECIPROCAL={l:set(map(norm,v.split('|'))) for l,v in {'en':'and you|what about you|you','pl':'a ty|a u ciebie|a co u ciebie','es':'y tu|y a ti','fr':'et toi|et vous','de':'und du|und dir','it':'e tu|e te','tr':'ya sen|sen','ru':'а ты|а у тебя','pt-br':'e voce|e vc','pt-pt':'e tu|e contigo'}.items()}

FAV_Q={l:pat(v) for l,v in {
'en':"favourite song|favorite song|favourite ariana song|favorite ariana song|which song do you like",
'pl':"ulubiona piosenka|ulubiony utwor|jaka piosenke lubisz|ktora piosenke lubisz",
'es':"cancion favorita|cancion preferida",
'fr':"chanson preferee|titre prefere",
'de':"lieblingslied|lieblingssong|welchen song",
'it':"canzone preferita|brano preferito",
'tr':"en sevdigin sarki|favori sarkin",
'ru':"любимая песня|любимую песню",
'pt-br':"musica favorita|musica preferida",
'pt-pt':"musica favorita|musica preferida"}.items()}
FAV_REPLY=dict(zip(('en','pl','es','fr','de','it','tr','ru','pt-br','pt-pt'),(
"I'd pick {song}. What about you?","Wybrałbym {song}. A Ty?","Elegiría {song}. Y tú?","Je choisirais {song}. Et toi?",
"Ich würde {song} wählen. Und du?","Sceglierei {song}. E tu?","{song} derdim. Ya sen?","Я бы выбрал {song}. А ты?",
"Eu escolheria {song}. E você?","Escolheria {song}. E tu?")))
