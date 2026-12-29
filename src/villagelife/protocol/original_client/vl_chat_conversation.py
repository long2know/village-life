"""V4.12.33 offline conversational NPCs. No external API or model."""
import re
import hashlib
import unicodedata

def norm(s):
    s = str(s).casefold().replace("’", "'").replace("ł", "l")
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", s)
                            if not unicodedata.combining(c)).split())

def phrases(s):
    return tuple(x.strip() for x in s.split("|") if x.strip())

# intent: English patterns / Polish patterns / English reactions / Polish reactions / follow-up questions
DATA = {}
def row(key,en,pl,er,pr,eq,pq):
    DATA[key] = (re.compile(en),re.compile(pl),phrases(er),phrases(pr),phrases(eq),phrases(pq))

row("greet",r"^(hi+|hey+|hello+|hiya|yo+|sup|heyy+|good morning|good evening)[ !?.]*$",r"^(czesc|hej+|siema|siemka|elo|witam|dzien dobry)[ !?.]*$",
    "Hey!|Hiii!|Yo!|Hey there!|Hello!|Nice to see you!|What's up!|Hey hey!",
    "Hej!|Siemka!|Cześć!|O, hej!|Elo!|Miło Cię widzieć!|No hej!|Witam!",
    "What's up?|How are you doing?|Anything new?|What are you up to?|How's the village?|What brings you here?|How's your day going?",
    "Co tam?|Jak leci?|Co porabiasz?|Jak tam wioska?|Co u Ciebie?|Co nowego?|Jak mija dzień?")
row("bye",r"\b(bye+|goodnight|good night|see you|gtg|gotta go|cya|brb|going to bed)\b",r"\b(dobranoc|pa pa|nara|do jutra|musze leciec|ide spac|do zobaczenia|zaraz wracam)\b",
    "See you!|Take care!|Catch you later!|Have a good one!|Rest well!|Talk soon!|Byeee!|Later!",
    "Pa!|Trzymaj się!|Do zobaczenia!|Miłego dnia!|Odpocznij!|Na razie!|Paaa!|Do następnego!","","")
row("thanks",r"^(thanks|thank you|thx|ty|tysm|appreciate it|thank u)\b",r"^(dzieki|dziekuje|thx|dzk|wielkie dzieki)\b",
    "Anytime!|No problem!|You're welcome!|Glad I could help!|Of course!|All good!|Don't mention it!|No worries!",
    "Nie ma sprawy!|Spoko!|Proszę bardzo!|Zawsze do usług!|Jasne!|Luzik!|Cała przyjemność po mojej stronie!|Nie ma za co!","","")
row("apology",r"\b(sorry|my bad|i apologize|didn't mean)\b",r"\b(sorki|sorry|przepraszam|moja wina|nie chcialem|nie chcialam)\b",
    "It's okay!|No worries.|We're good.|No harm done.|Thanks for saying that.|All good here.",
    "Spoko!|Nic się nie stało.|W porządku.|Luz.|Dzięki, że to mówisz.|Nie ma problemu.","","")
row("bad_exam",r"\b(failed|flunked|didn't pass|bad grade)\b.*\b(exam|test|school|grade)\b|\bfailed my exam\b",r"\b(nie zdalem|nie zdalam|oblalem|oblalam|jedynke|slaba ocene|nie zdam)\b",
    "Ah, that's rough.|That must be frustrating.|Oof, exams can be brutal.|I'm sorry it went that way.|One result doesn't define you.|That really sucks.",
    "Kurczę, współczuję.|To musi być frustrujące.|Aj, egzaminy potrafią dać w kość.|Przykro mi.|Jedna ocena to nie wszystko.|Słabo wyszło, co?",
    "Was it harder than expected?|Can you retake it?|Which part was the worst?|Want to talk about it?",
    "Było trudniej niż myślałeś?|Można poprawić?|Co było najtrudniejsze?|Chcesz o tym pogadać?")
row("celebrate",r"\b(passed (my|the|an)|got (an a|a good grade|promoted|accepted|the job)|won|finally did it|graduated|i succeeded)\b",r"\b(zdalem|zdalam|wygralem|wygralam|udalo mi sie|dostalem prace|dostalam prace|dostalem piatke|dostalam piatke)\b",
    "LET'S GO!|Congrats!!|That's huge!|Yesss, well done!|You did it!|That's amazing news!|Wooo!|So happy for you!",
    "LECIMY!|Gratulacje!!|Ale super!|No i pięknie!|Udało się!|Mega wiadomość!|Brawooo!|Ale się cieszę!",
    "How are you celebrating?|How did it feel?|Were you expecting that?|What's next for you?|How long did you work for it?",
    "Jak to świętujesz?|Jakie uczucie?|Spodziewałeś się tego?|Co teraz planujesz?|Długo się przygotowywałeś?")
row("birthday",r"\b(birthday|bday|turned \d+)\b",r"\b(urodziny|urodzinki|koncze \d+ lat|skonczylem \d+ lat)\b",
    "Happy birthday if it's yours!|Birthday time!|Hope it's a good one.|Cake day!|That sounds like a reason to celebrate.",
    "Sto lat, jeśli to Twoje!|Czas na świętowanie!|Oby to był super dzień.|Torcik!|Brzmi jak okazja do imprezy.",
    "Any plans to celebrate?|What kind of cake would you pick?|Are you doing anything fun?",
    "Masz plany na świętowanie?|Jaki tort byś wybrał?|Robisz coś fajnego?")
row("sad",r"\b(i('m| am| feel) (so |really |very )?(sad|upset|lonely|down|depressed|unhappy)|crying|bad day|feel awful|miss (someone|my friend))\b",r"\b(jest mi smutno|smutno mi|jestem smutn[ya]|czuje sie (zle|samotnie)|placze|mam dola|zly dzien|tesknie)\b",
    "I'm sorry you're having a rough time.|Sending some kindness your way.|That sounds really difficult.|I'm sorry today is going like that.|You don't have to be cheerful all the time.",
    "Przykro mi, że masz ciężki czas.|Trzymaj się.|To brzmi naprawdę trudno.|Przykro mi, że tak mija Ci dzień.|Nie musisz cały czas mieć dobrego humoru.",
    "Want to talk about what happened?|Would a little distraction help?|What's been going on?",
    "Chcesz pogadać o tym, co się stało?|Może przyda się chwila oddechu od tego?|Co się dzieje?")
row("stress",r"\b(stress(ed|ful)?|anxious|nervous|worried|panic|overwhelmed)\b",r"\b(stres|stresuje|stresuj[eą]|boje sie|martwie sie|denerwuje|panikuje|przytloczon[ya])\b",
    "That sounds stressful.|Oof, that's a lot to deal with.|Take it one thing at a time.|I hope it gets easier.|Waiting can be the worst part.",
    "To brzmi stresująco.|Kurczę, sporo tego.|Po kolei, bez pośpiechu.|Oby zrobiło się lżej.|Czekanie bywa najgorsze.",
    "What's worrying you most?|Is something coming up soon?|Would talking about it help?",
    "Co najbardziej Cię martwi?|Coś się zbliża?|Chcesz o tym pogadać?")
row("tired",r"\b(tired|exhausted|sleepy|can't sleep|insomnia|no sleep)\b",r"\b(zmeczon[ya]|spiacy|spiaca|nie moge spac|niewyspan[ya]|padam)\b",
    "Oof, low battery mode.|Hope you get some rest.|Sounds like a long day.|Sleep sounds pretty good right now.|A quiet break might be nice.",
    "Tryb niskiego poziomu baterii XD|Oby udało się odpocząć.|Brzmi jak długi dzień.|Sen brzmi teraz kusząco.|Przerwa chyba by się przydała.",
    "Was today busy?|Are you planning to rest soon?|What kept you up?",
    "Dużo się dziś działo?|Będziesz niedługo odpoczywać?|Co Cię trzymało na nogach?")
row("bored",r"\b(bored|boring|nothing to do|entertain me)\b",r"\b(nudzi mi sie|nudze sie|nuda|nie mam co robic|nudno)\b",
    "Same energy lol.|We need a new topic then.|Okay, let's fix that.|Time for a random conversation.|The chat is open for a reason.",
    "Rel XD|To trzeba zmienić temat.|Dobra, coś wymyślimy.|Czas na losową rozmowę.|Czat od czegoś jest.",
    "Music, games or random questions?|Want a silly question?|What's the weirdest thing in your village?|Would you rather fly or be invisible?",
    "Muzyka, gry czy losowe pytania?|Chcesz głupie pytanie?|Co jest najdziwniejsze w Twojej wiosce?|Wolisz latać czy być niewidzialnym?")
row("happy",r"\b(i('m| am| feel) (so |really |very )?(happy|excited|great|good)|best day|great day|so excited)\b",r"\b(jestem (szczesliw[ya]|podekscytowan[ya]|zadowolon[ya])|czuje sie super|mam dobry humor|super dzien|ciesze sie)\b",
    "Love that energy!|That's nice to hear.|Yesss!|Good vibes today.|I'm glad things are going well.|That's the spirit!",
    "Ale dobra energia!|Miło to słyszeć.|Taaak!|Dziś dobre wibracje.|Fajnie, że dobrze leci.|No i super!",
    "What made your day?|Anything special happen?|What are you looking forward to?",
    "Co poprawiło Ci dzień?|Coś szczególnego się stało?|Na co się teraz cieszysz?")
row("howare",r"\b(how are (you|u)|how r (you|u)|hru|how('s| is) it going|how('s| is) your day|wyd|what are you doing|what('s| is) up)\b",r"\b(co tam|jak leci|jak sie masz|co slychac|co robisz|jak tam|jak mija ci dzien)\b",
    "Pretty good, just chilling.|Doing okay!|All good here.|Not bad at all.|In a chatty mood today.|Taking it easy.|I'm vibing in the village.|Feeling pretty relaxed.",
    "Całkiem dobrze, chilluję.|Jest okej!|U mnie spoko.|Całkiem nieźle.|Dziś mam ochotę pogadać.|Na spokojnie.|Siedzę sobie w wiosce.|Luzik.",
    "And you?|How about you?|What are you up to?|How's your day been?|Any plans for today?",
    "A Ty?|Co u Ciebie?|Co porabiasz?|Jak Ci mija dzień?|Masz dziś jakieś plany?")
row("school",r"\b(school|homework|teacher|classroom|stud(y|ying)|exam|test|college|university|lesson|assignment|maths?|physics)\b",r"\b(szkola|szkole|szkoly|nauka|ucze|nauczyciel|sprawdzian|kartkowka|egzamin|studia|matma|matematyka|lekcje|zadanie domowe)\b",
    "School can be a lot sometimes.|Some subjects are way harder than others.|Revision gets old fast.|I respect the effort.|Homework always shows up at the worst time.|Exams are such a mood.",
    "Szkoła czasem daje popalić.|Niektóre przedmioty są dużo trudniejsze.|Powtórki potrafią znudzić.|Szanuję za wysiłek.|Praca domowa zawsze w najgorszym momencie.|Egzaminy, ech.",
    "Which subject are you doing?|Is it for a test?|How's the studying going?|Is it hard or just boring?|When is it due?",
    "Z jakiego przedmiotu?|To na sprawdzian?|Jak idzie nauka?|Trudne czy po prostu nudne?|Na kiedy to masz?")
row("work",r"\b(work|job|shift|boss|coworker|salary|interview)\b",r"\b(praca|pracy|prace|zmiana w pracy|szef|rozmowa kwalifikacyjna|wyplata)\b",
    "Work can really eat up a day.|Hope the shift goes smoothly.|A break sounds earned.|That sounds like a busy schedule.|Some days at work just drag.",
    "Praca potrafi zająć cały dzień.|Oby zmiana poszła spokojnie.|Przerwa chyba zasłużona.|Brzmi jak napięty grafik.|Czasem godziny się dłużą.",
    "What kind of work?|Was it busy today?|When do you finish?|Do you enjoy it?",
    "Co robisz w pracy?|Duży ruch dzisiaj?|Kiedy kończysz?|Lubisz tę pracę?")
row("ariana",r"\b(ariana|arianators?|eternal sunshine|thank u,? next|positions|dangerous woman|sweetener|yours truly|my everything|7 rings|no tears left to cry|we can't be friends|into you|god is a woman|break free|one last time|pov|yes,? and|glinda)\b",r"\b(ariana|arianators?|eternal sunshine|thank u,? next|positions|dangerous woman|sweetener|yours truly|my everything|7 rings|no tears left to cry|we can't be friends|into you|god is a woman|break free|one last time|glinda)\b",
    "Ari has such a recognizable voice.|Her harmonies are so good.|Her eras have completely different vibes.|The vocal layering is a whole experience.|Ariana's discography has range.|I love a good Ariana playlist.|Her live vocals are a fun topic.",
    "Ari ma taki rozpoznawalny głos.|Jej harmonie są świetne.|Każda era ma inny klimat.|Warstwy wokali robią wrażenie.|Jej dyskografia jest różnorodna.|Playlista Ari to dobry pomysł.|Jej wokal na żywo to ciekawy temat.",
    "Favourite Ariana song?|Which era is your favourite?|Sweetener or thank u, next?|Do you prefer the ballads or the bops?|Any underrated Ari track?|What's your top three?",
    "Ulubiona piosenka Ari?|Która era najlepsza?|Sweetener czy thank u, next?|Wolisz ballady czy bopy?|Jaki jej utwór jest niedoceniany?|Jakie jest Twoje top 3?")
row("music",r"\b(music|song|singer|album|playlist|concert|band|rap|pop music|lyrics|spotify|headphones|artist)\b",r"\b(muzyka|muzyki|piosenk[aię]|utwor|album|plyta|koncert|wokal|piosenkarz|playlista|spotify|slucham)\b",
    "Music changes the whole mood.|A good playlist is elite.|Some songs never get old.|I love finding a new favourite track.|Live versions hit different.|A song can get stuck in your head for days.",
    "Muzyka zmienia cały nastrój.|Dobra playlista to podstawa.|Niektóre piosenki się nie nudzą.|Fajnie odkrywać nowe ulubione utwory.|Wersje live mają inny klimat.|Piosenka potrafi chodzić za człowiekiem przez dni.",
    "Who are you listening to?|What's on repeat lately?|Favourite album?|Any song recommendation?|Do you like concerts?",
    "Kogo słuchasz?|Co ostatnio leci w kółko?|Ulubiony album?|Polecisz jakąś piosenkę?|Lubisz koncerty?")
row("gaming",r"\b(games?|gaming|minecraft|roblox|sims|fortnite|stardew|animal crossing|genshin|steam|console|playstation|xbox)\b",r"\b(gry|gra|grac|gram|grales|gralas|minecraft|roblox|simsy|fortnite|stardew|konsola|playstation|xbox)\b",
    "Gaming is a good way to unwind.|Cozy games are such a vibe.|Some games eat up hours without warning.|Building and exploring are the fun parts.|A good game is hard to put down.",
    "Gry to dobry sposób na relaks.|Przytulne gry mają klimat.|Niektóre gry pożerają godziny.|Budowanie i odkrywanie to fajna sprawa.|Od dobrej gry trudno się oderwać.",
    "What are you playing lately?|What's your favourite game?|Solo or with friends?|Do you prefer building or exploring?",
    "W co ostatnio grasz?|Jaka jest Twoja ulubiona gra?|Solo czy ze znajomymi?|Wolisz budować czy odkrywać?")
row("film",r"\b(movie|film|series|netflix|anime|show|episode|cinema|wicked|tv)\b",r"\b(film|filmy|serial|seriale|netflix|anime|odcinek|kino|wicked)\b",
    "A good film night sounds great.|Some endings stay with you.|I like a story with good characters.|Binge-watching can get out of hand.|The soundtrack can make a scene.",
    "Dobry wieczór filmowy brzmi super.|Niektóre zakończenia zostają w głowie.|Dobre postacie robią robotę.|Oglądanie seriali potrafi wciągnąć.|Soundtrack robi klimat.",
    "What are you watching?|Would you recommend it?|Favourite character?|What genre do you like?",
    "Co oglądasz?|Polecasz?|Ulubiona postać?|Jaki gatunek lubisz?")
row("food_real",r"\b(pizza|burger|pasta|chocolate|coffee|tea|ice cream|sushi|breakfast|lunch|dinner|snack|ramen|hungry)\b",r"\b(pizza|burger|makaron|czekolada|kaw[ae]|herbat[ae]|lody|sushi|sniadanie|obiad|kolacja|przekaska|ramen|glodn[ya])\b",
    "Now I'm thinking about snacks.|That sounds tasty.|Food talk always makes me hungry.|A good meal fixes the vibe.|Comfort food is underrated.",
    "Teraz myślę o przekąskach.|Brzmi smacznie.|Od gadania o jedzeniu robi się głodnym.|Dobry posiłek poprawia klimat.|Comfort food jest niedoceniane.",
    "What's your favourite food?|Sweet or salty?|Do you cook it yourself?|What would you eat right now?",
    "Jakie jest Twoje ulubione jedzenie?|Słodkie czy słone?|Robisz to samemu?|Co byś teraz zjadł?")
row("weather",r"\b(weather|rain(ing)?|snow(ing)?|sunny|cold outside|hot outside|winter|summer|autumn|spring|storm)\b",r"\b(pogoda|deszcz|pada|snieg|mroz|zimno|goraco|zima|lato|jesien|wiosna|burza)\b",
    "Weather really changes the mood.|Cozy indoor time sounds good.|Some days are made for staying inside.|I like the changing seasons.|That sounds like a day for a warm drink.",
    "Pogoda serio zmienia nastrój.|Przytulny dzień w domu brzmi dobrze.|Niektóre dni są idealne na siedzenie w środku.|Lubię zmiany pór roku.|Brzmi jak dzień na ciepły napój.",
    "What's it like where you are?|Which season is your favourite?|Do you like rainy days?",
    "Jaka jest pogoda u Ciebie?|Ulubiona pora roku?|Lubisz deszczowe dni?")
row("pets",r"\b(pet|pets|cat|cats|dog|dogs|kitten|puppy|hamster|rabbit)\b",r"\b(zwierzak|zwierzeta|kot|kota|koty|pies|psa|psy|kotek|szczeniak|chomik|krolik)\b",
    "Pets are adorable.|Animals have so much personality.|Tiny paws are everything.|They can make an ordinary day better.|Pet stories are always welcome.",
    "Zwierzęta są urocze.|Mają tyle charakteru.|Małe łapki są najlepsze.|Potrafią poprawić zwykły dzień.|Historie o zwierzakach zawsze mile widziane.",
    "Do you have one?|What's their name?|Cats or dogs?|Any funny pet stories?",
    "Masz jakiegoś zwierzaka?|Jak ma na imię?|Koty czy psy?|Masz zabawną historię o zwierzaku?")
row("travel",r"\b(travel|trip|vacation|holiday|airport|flight|beach|hotel|visit (paris|london|rome|new york))\b",r"\b(podroz|wycieczka|wakacje|urlop|lotnisko|samolot|plaza|hotel|wyjazd)\b",
    "A change of scenery sounds nice.|Exploring somewhere new is exciting.|Packing is always the less fun part.|A little adventure sounds great.|Travel stories are fun to hear.",
    "Zmiana otoczenia brzmi dobrze.|Odkrywanie nowych miejsc jest ekscytujące.|Pakowanie to mniej fajna część.|Mała przygoda brzmi super.|Fajnie słuchać historii z podróży.",
    "Where are you going?|Beach or city break?|What's your dream destination?|Have you been there before?",
    "Dokąd jedziesz?|Plaża czy zwiedzanie miasta?|Wymarzone miejsce?|Byłeś tam wcześniej?")
row("tech",r"\b(iphone|ipad|android|computer|pc|laptop|phone|tablet|coding|programming|app|software|tech|battery|windows)\b",r"\b(iphone|ipad|android|komputer|laptop|telefon|tablet|kodowanie|programowanie|aplikacja|bateria|windows)\b",
    "Tech can be fun and frustrating.|A smooth app makes a big difference.|Debugging can take forever.|Devices have their own little quirks.|It's satisfying when something finally works.",
    "Technologia potrafi być fajna i frustrująca.|Płynna aplikacja robi różnicę.|Debugowanie potrafi trwać wieki.|Urządzenia mają swoje humory.|Jak w końcu działa, to jest satysfakcja.",
    "What device are you using?|Are you fixing something?|What are you working on?|Did it work?",
    "Z jakiego urządzenia korzystasz?|Naprawiasz coś?|Nad czym pracujesz?|Udało się?")
row("nostalgia",r"\b(village life|playdemic|old village|original game|revival|nostalgia|miss this game|servers shut)\b",r"\b(village life|playdemic|stara gra|oryginalna gra|nostalgia|powrot gry|serwery)\b",
    "Village Life has such a cozy atmosphere.|The little animations are so memorable.|The original village music is a vibe.|Seeing the old game again feels special.|The family trees are one of my favourite details.",
    "Village Life ma taki przytulny klimat.|Te animacje zapadają w pamięć.|Stara muzyka wioski ma klimat.|Fajnie znów zobaczyć tę grę.|Drzewa rodzinne to jeden z moich ulubionych detali.",
    "When did you first play?|What do you miss most?|Which part of the old game was your favourite?|Do you remember your first village?",
    "Kiedy pierwszy raz grałeś?|Za czym najbardziej tęsknisz?|Co najbardziej lubiłeś w starej grze?|Pamiętasz pierwszą wioskę?")
row("wedding",r"\b(wedding|marriage|married|marry|bride|groom|husband|wife)\b",r"\b(slub|slubu|wesele|malzenstwo|malzenstwa|panna mloda|pan mlody|maz|zona)\b",
    "The wedding animations are so cute.|A new couple is exciting.|I love the little celebrations.|Wedding day in the village hits different.|Watching the families grow is lovely.",
    "Animacje ślubne są urocze.|Nowa para to ekscytująca sprawa.|Lubię te małe uroczystości.|Dzień ślubu w wiosce ma swój klimat.|Fajnie patrzeć, jak rodziny rosną.",
    "Which villagers are getting married?|Are you planning a wedding?|Did you watch the ceremony?|Any favourite couple?",
    "Którzy osadnicy biorą ślub?|Planujesz ślub?|Oglądałeś ceremonię?|Masz ulubioną parę?")
row("baby",r"\b(baby|babies|pregnan(t|cy)|twins|newborn|crib|birth|children|kids)\b",r"\b(dziecko|dzieci|blizniaki|ciaza|ciazy|urodzil|urodzila|lozeczko|niemowle|maluch)\b",
    "The village babies are adorable.|Twins are always a surprise.|Choosing names is half the fun.|Watching them grow up is so cute.|The little family trees are lovely.",
    "Dzieci w wiosce są urocze.|Bliźniaki to zawsze niespodzianka.|Wybieranie imion to połowa zabawy.|Fajnie patrzeć, jak dorastają.|Drzewa rodzinne są śliczne.",
    "Any new babies in your village?|Do you have names picked out?|Have you had twins?|How many kids are in your village?",
    "Masz nowe dzieci w wiosce?|Masz już wybrane imiona?|Miałeś bliźniaki?|Ile dzieci jest w wiosce?")
row("dating",r"\b(dating|date|matchmaking|engaged|engagement|single villager|wants love|find love)\b",r"\b(randka|randki|randek|zaręczyny|zareczyny|zareczyn|singiel|szuka milosci|dobieranie par)\b",
    "Finding a match can take patience.|I like seeing which villagers end up together.|The dating list is fun to explore.|A good match is worth the wait.|Some couples are just meant to be.",
    "Znalezienie pary wymaga cierpliwości.|Lubię patrzeć, kto z kim kończy.|Lista randek jest ciekawa.|Na dobrą parę warto poczekać.|Niektóre pary po prostu pasują do siebie.",
    "Who are you trying to match?|Any villagers waiting for love?|Do you use the Friends dating list?",
    "Kogo próbujesz połączyć?|Ktoś czeka na miłość?|Korzystasz z randek przez Friends?")
row("building",r"\b(build(ing)?|upgrade|decorate|decorations?|layout|house|farmhouse|storage|place and visit)\b",r"\b(budowa|buduje|budynek|budynki|ulepszenie|ulepszam|dekoracje|dekoruje|dom|farma|magazyn)\b",
    "Planning a layout is half the fun.|Upgrades can take a while.|Decorations make each village feel different.|I like leaving a little room around the paths.|A finished building is so satisfying.",
    "Planowanie układu to połowa zabawy.|Ulepszenia czasem długo trwają.|Dekoracje nadają wiosce charakter.|Lubię trochę miejsca przy ścieżkach.|Ukończony budynek daje satysfakcję.",
    "What are you building?|Which region is it in?|Are you upgrading or decorating?|What's next on your list?",
    "Co budujesz?|W którym regionie?|Ulepszasz czy dekorujesz?|Co następne na liście?")
row("woodland",r"\b(woodland|forest village)\b",r"\b(woodland|lesna wioska|las)\b",
    "Woodland is the classic cozy region.|Those forest paths look lovely.|Woodland has such a nostalgic feel.|The greenery is really pretty.",
    "Woodland to klasyczna przytulna kraina.|Leśne ścieżki są śliczne.|Woodland ma nostalgiczny klimat.|Ta zieleń jest piękna.",
    "How have you arranged Woodland?|Do you keep many villagers there?|Is it your favourite region?",
    "Jak urządziłeś Woodland?|Masz tam wielu osadników?|To Twój ulubiony region?")
row("riverside",r"\b(riverside|fishing hut|fishing boat|fish(ing)?|river rescue)\b",r"\b(riverside|lowienie|ryby|ryba|river rescue|chata rybacka)\b",
    "Riverside is a lovely change of scenery.|Fishing is a nice part of the village.|I like the little river paths.|The Riverside crops add variety.",
    "Riverside to fajna odmiana.|Łowienie ryb jest ciekawą częścią wioski.|Lubię ścieżki przy rzece.|Uprawy w Riverside dodają różnorodności.",
    "Are you fishing there?|Have you done River Rescue?|What are you growing in Riverside?",
    "Łowisz tam ryby?|Zrobiłeś River Rescue?|Co uprawiasz w Riverside?")
row("mountains",r"\b(mountains?|hunting lodge|hunting sled|hunting|hunt)\b",r"\b(mountains|gory|gorach|polowanie|poluje|mysliwski)\b",
    "The mountain scenery is beautiful.|Hunting adds a different kind of task.|The high paths have a lovely atmosphere.|Mountains feels so different from Woodland.",
    "Górskie widoki są piękne.|Polowanie dodaje inny rodzaj zadań.|Wysokie ścieżki mają klimat.|Mountains jest zupełnie inne niż Woodland.",
    "Have you unlocked Mountains?|What are you hunting?|How is your mountain village coming along?",
    "Odblokowałeś Mountains?|Na co polujesz?|Jak rozwija się górska wioska?")
row("resources",r"\b(wood|stone|materials?|resources?|gather(ing)?|seeds?|meat|inventory|logs)\b",r"\b(drewno|kamien|kamienia|materialy|surowce|zbieram|zbieranie|nasiona|mieso|ekwipunek)\b",
    "Gathering takes some patience.|I always like to keep spare materials.|Friends can be useful for resources.|Long tasks feel good when they finish.|Supplies disappear so fast sometimes.",
    "Zbieranie wymaga cierpliwości.|Zapas materiałów się przydaje.|Znajomi mogą pomóc z surowcami.|Długie zadania fajnie kończyć.|Zapasy czasem znikają błyskawicznie.",
    "What do you need most?|Which task takes you longest?|Are you saving up for a building?",
    "Czego najbardziej potrzebujesz?|Które zadanie trwa najdłużej?|Zbierasz na jakiś budynek?")
row("gems",r"\b(gems?|diamonds?|wheel|gacha|daily spin|hero charm|prize|reward)\b",r"\b(diamenty|diamentow|klejnoty|kolo fortuny|gacha|nagroda|nagrody|losowanie)\b",
    "Saving gems takes willpower.|The wheel is always a little suspenseful.|A rare prize feels amazing.|I try not to spend everything at once.|A lucky spin can make your day.",
    "Oszczędzanie diamentów wymaga silnej woli.|Koło zawsze trzyma w napięciu.|Rzadka nagroda cieszy.|Lepiej nie wydawać wszystkiego naraz.|Szczęśliwe losowanie potrafi poprawić dzień.",
    "What are you saving gems for?|Did you get anything good?|What's your dream prize?",
    "Na co oszczędzasz diamenty?|Wylosowałeś coś dobrego?|Jaka jest wymarzona nagroda?")
row("fun",r"\b(toys?|happiness|super dance|dance area|bubble bath|playground|villager wants)\b",r"\b(zabawki|zabawka|szczescie|super dance|taniec|bubble bath|plac zabaw|potrzeby osadnikow)\b",
    "The little play animations are great.|Happy villagers make the village feel alive.|The dance area is fun to watch.|I love seeing villagers use their toys.",
    "Animacje zabawy są świetne.|Szczęśliwi osadnicy ożywiają wioskę.|Fajnie oglądać tańce.|Lubię, gdy osadnicy korzystają z zabawek.",
    "Which toy do you like most?|What are your villagers asking for?|Have you unlocked a fun building lately?",
    "Którą zabawkę lubisz najbardziej?|Czego chcą osadnicy?|Odblokowałeś ostatnio coś do zabawy?")
row("friends",r"\b(friends?|friendship|visit(ing)?|inbox|gift|add me)\b",r"\b(znajomi|znajomych|przyjaciel|przyjaciele|odwiedzam|odwiedziny|skrzynka|prezent|dodaj mnie)\b",
    "Visiting different villages is fun.|Friends make the village feel lively.|I like seeing other layouts.|Sharing materials is a nice feature.|Good neighbours make a difference.",
    "Odwiedzanie różnych wiosek jest fajne.|Znajomi ożywiają wioskę.|Lubię oglądać inne układy.|Dzielenie się materiałami jest fajne.|Dobrzy sąsiedzi robią różnicę.",
    "Do you visit villages often?|What do you look for in a village?|Are you collecting gifts today?",
    "Często odwiedzasz wioski?|Na co zwracasz uwagę w wiosce?|Zbierasz dziś prezenty?")
row("laugh",r"^(lol+|lmao+|lmfao+|haha+|ahah+|xd+|rofl|dead|im dead|i'm dead)[ !?.]*$",r"^(xd+|xddd+|haha+|ahah+|bek[ai]|rel|umieram|lol+)[ !?.]*$",
    "LMAO|LOL|I'm done XD|Okay that got me.|The chaos!|Mood.|Not me laughing too.|Haha!",
    "XDDD|Rel|Nie no XD|Dobra, to mnie rozbawiło.|Ale chaos!|Mood.|Ja też się śmieję.|Haha!","","")
row("agree",r"^(yes+|yeah+|yep|yup|sure|fr|for real|true|exactly|same|real|i agree|of course|absolutely)[ !?.]*$",r"^(tak+|taaak+|no tak|dokladnie|prawda|rel|zgadzam sie|jasne|pewnie|no wlasnie)[ !?.]*$",
    "Exactly!|Right?!|Glad we agree.|Yeah, I get you.|Fr.|Fair enough.|Same vibe.|I can see that.",
    "Dokładnie!|No nie?!|Zgadzamy się.|No, rozumiem.|Rel.|Jasna sprawa.|Ten sam klimat.|Też to widzę.","","")
row("disagree",r"^(no+|nope|nah|not really|i disagree|don't think so|i don't think so)[ !?.]*$",r"^(nie+|raczej nie|nie bardzo|nie zgadzam sie|nie sadze)[ !?.]*$",
    "Fair enough.|That's okay.|Different tastes!|I get that.|No worries.|That's your call.|I see.",
    "Spoko.|W porządku.|Każdy ma inny gust!|Rozumiem.|Nie ma sprawy.|Twoja decyzja.|Rozumiem.","","")
row("confused",r"^(what|huh|wdym|what do you mean|i don't understand|i dont understand|wut)[ !?.]*$",r"^(co|coo+|o co chodzi|co masz na mysli|nie rozumiem|jak to)[ !?.]*$",
    "Sorry if that sounded confusing.|I might have worded that badly.|Good question.|Let me put it another way.|Which part was unclear?",
    "Sorki, jeśli niejasno napisałem.|Może źle to ująłem.|Dobre pytanie.|Spróbujmy inaczej.|Która część jest niejasna?","","")
row("joke",r"\b(tell (me )?a joke|make me laugh|funny joke|knock knock)\b",r"\b(opowiedz zart|powiedz zart|rozsmiesz mnie|dowcip)\b",
    "Why did the scarecrow win an award? He was outstanding in his field.|Why did the tomato blush? It saw the salad dressing.|Why did the computer get cold? It left its Windows open.|Why did the bicycle fall over? It was two-tired.|Why don't eggs tell jokes? They'd crack each other up.",
    "Co mówi zero do ósemki? Fajny pasek!|Dlaczego komputer zmarzł? Miał otwarte okna.|Co robią dwa kable? Łączą się.|Co mówi ściana do ściany? Spotkamy się na rogu.",
    "Want another one?|Was that bad enough?","Jeszcze jeden?|Wystarczająco suchy?")
row("identity",r"\b(are you (a )?(bot|human|real|npc)|who are you|what('s| is) your name)\b",r"\b(jestes botem|jestes czlowiekiem|jestes prawdziwy|kim jestes|jak masz na imie)\b",
    "I'm {name}, a local NPC in Village Life.|I'm a simulated village neighbour, not a real player.|I'm an offline chat character called {name}.",
    "Jestem {name}, lokalnym NPC w Village Life.|Jestem symulowanym sąsiadem wioski, nie prawdziwym graczem.|Mam na imię {name} i jestem postacią czatu offline.",
    "What would you like to chat about?|How's your village going?",
    "O czym chcesz pogadać?|Jak tam Twoja wioska?")
row("unknown",r"(?!)",r"(?!)",
    "Tell me a bit more.|I'm curious what you mean.|Oh, interesting.|Go on, I'm listening.|I might be missing some context.|What's the story there?|I don't know enough about that yet.|Hmm, okay.",
    "Opowiedz coś więcej.|Ciekawi mnie, co masz na myśli.|O, ciekawe.|Pisz dalej.|Chyba brakuje mi kontekstu.|Jaka jest historia?|Jeszcze za mało o tym wiem.|Hmm, okej.",
    "What happened?|How do you feel about it?|What made you bring it up?|Can you explain a little?|What's your take on it?",
    "Co się stało?|Co o tym myślisz?|Co Cię na to naprowadziło?|Możesz trochę wyjaśnić?|Jakie masz zdanie?")


row("married_news",r"\b(got married|just married|getting married|had twins|had a baby|just had a baby|gave birth)\b",r"\b(wzial slub|wziela slub|wzieli slub|urodzil[ao] sie|mam blizniaki|mam dziecko|beda mieli dziecko)\b",
    "Awww, congratulations!|That's such sweet news!|Yesss, a new chapter!|That's lovely!|Big congrats!|What a cute moment!",
    "Awww, gratulacje!|Ale słodka wiadomość!|Nowy rozdział!|Ale fajnie!|Wielkie gratulacje!|Jaki uroczy moment!",
    "Who was it?|What happened next?|Did you pick names?|How did it go?","Kto to?|Co było dalej?|Masz już imiona?|Jak poszło?")
row("opinion",r"\b(what do you think|do you agree|your opinion|do you like me|do you like it)\b",r"\b(co o tym myslisz|co sadzisz|zgadzasz sie|twoje zdanie|lubisz mnie|podoba ci sie)\b",
    "I can see different sides of it.|Depends on the details, tbh.|I'm curious what you think first.|I'd need to hear a bit more.|I like hearing different opinions.",
    "Widzę różne strony tego.|To zależy od szczegółów.|Ciekawi mnie najpierw Twoje zdanie.|Muszę usłyszeć trochę więcej.|Lubię słuchać różnych opinii.",
    "What makes you feel that way?|What's your take?|What part do you mean?","Dlaczego tak myślisz?|Jakie masz zdanie?|Którą część masz na myśli?")
row("compliment",r"\b(you('re| are) (so |really )?(nice|kind|funny|cool|sweet|awesome|the best)|love chatting with you)\b",r"\b(jestes (super|fajny|fajna|mily|mila|zabawny|zabawna)|lubie z toba gadac)\b",
    "Aww, thanks!|That's sweet of you.|You're making the chat a good place.|Appreciate it!|Haha, thank you!",
    "Aww, dzięki!|Ale miło z Twojej strony.|Fajnie się z Tobą rozmawia.|Doceniam!|Haha, dzięki!","","")
row("hobbies",r"\b(hobby|hobbies|drawing|painting|reading|books?|novel|writing|photography|crafting|knitting|singing)\b",r"\b(hobby|rysuje|rysowanie|malowanie|czytam|ksiazka|ksiazki|pisanie|fotografia|spiewanie|szydelkowanie)\b",
    "It's nice having a creative outlet.|A hobby can make a day feel much better.|Learning something new is satisfying.|I like hearing what people make.|Creative time is always worth it.",
    "Fajnie mieć kreatywne zajęcie.|Hobby może poprawić cały dzień.|Uczenie się nowych rzeczy daje satysfakcję.|Lubię słuchać o tym, co ludzie tworzą.|Czas na kreatywność jest ważny.",
    "How did you get into it?|What are you making lately?|Do you have a favourite style?|How long have you been doing that?",
    "Jak to się zaczęło?|Co ostatnio tworzysz?|Masz ulubiony styl?|Od jak dawna to robisz?")
row("sports",r"\b(football|soccer|basketball|tennis|volleyball|gym|running|workout|swimming|training|sport|sports)\b",r"\b(pilka nozna|koszykowka|siatkowka|tenis|silownia|bieganie|trening|plywanie|sport)\b",
    "A little movement can feel great.|Training takes dedication.|Watching a close game is exciting.|It's fun finding a sport you enjoy.|Progress feels satisfying.",
    "Trochę ruchu potrafi poprawić dzień.|Trening wymaga zaangażowania.|Wyrównany mecz jest ekscytujący.|Fajnie znaleźć sport, który się lubi.|Postępy dają satysfakcję.",
    "Do you play or watch?|How often do you train?|Favourite team?|What got you into it?",
    "Grasz czy oglądasz?|Jak często trenujesz?|Ulubiona drużyna?|Jak się to zaczęło?")
row("fashion",r"\b(fashion|outfit|clothes|clothing|makeup|haircut|hairstyle|shoes|style|shopping)\b",r"\b(moda|ubrania|stylizacja|makijaz|fryzura|buty|zakupy|styl)\b",
    "Personal style is fun to explore.|A good outfit can change the vibe.|Trying something new can be fun.|Comfort and style can go together.|Little details make a difference.",
    "Fajnie odkrywać własny styl.|Dobra stylizacja zmienia klimat.|Próbowanie nowości jest fajne.|Wygoda i styl mogą iść w parze.|Małe detale robią różnicę.",
    "What kind of style do you like?|Any favourite colours?|Are you trying a new look?",
    "Jaki styl lubisz?|Masz ulubione kolory?|Próbujesz nowego wyglądu?")
row("memes",r"\b(meme|memes|tiktok|reels|youtube|viral|trend|brainrot|skibidi)\b",r"\b(mem|memy|tiktok|rolki|youtube|viral|trend|brainrot|skibidi)\b",
    "The internet is pure chaos sometimes.|Some memes are too accurate.|One video turns into fifty real quick.|The most random things go viral.|My imaginary feed is in shambles lol.",
    "Internet to czasem czysty chaos.|Niektóre memy trafiają za dobrze.|Jeden filmik i nagle jest pięćdziesiąt.|Najdziwniejsze rzeczy robią się viralem.|Mój wyobrażony feed płonie XD.",
    "What did you see?|Which meme got you lately?|Is it actually funny or just cursed?",
    "Co widziałeś?|Jaki mem ostatnio Cię rozbawił?|To jest śmieszne czy po prostu cursed?")
row("relationships",r"\b(boyfriend|girlfriend|crush|breakup|broke up|relationship|my partner|heartbroken)\b",r"\b(chlopak|dziewczyna|crush|rozstanie|zerwalem|zerwalam|zwiazek|partner|partnerka|zlamane serce)\b",
    "Relationships can be complicated.|Feelings aren't always straightforward.|That sounds personal.|I hope things work out for you.|It's okay to take your time with feelings.",
    "Relacje bywają skomplikowane.|Uczucia nie zawsze są proste.|To brzmi osobiście.|Oby wszystko dobrze się ułożyło.|Z uczuciami nie trzeba się spieszyć.",
    "How do you feel about it?|Do you want to talk about what happened?|What matters most to you here?",
    "Co czujesz?|Chcesz pogadać o tym, co się stało?|Co jest dla Ciebie najważniejsze?")
row("health",r"\b(i('m| am) sick|i feel sick|headache|fever|cold symptoms|stomach ache|illness|not feeling well)\b",r"\b(jestem chory|jestem chora|bol glowy|boli mnie|goraczka|przeziebienie|zle sie czuje)\b",
    "Sorry you're not feeling well.|Hope you feel better soon.|Take care of yourself.|That sounds unpleasant.|A quiet day might be a welcome break.",
    "Przykro mi, że źle się czujesz.|Oby szybko przeszło.|Dbaj o siebie.|To brzmi nieprzyjemnie.|Spokojny dzień może się przydać.",
    "Have you been able to rest?|Is someone there to help if needed?",
    "Masz możliwość odpocząć?|Jest ktoś, kto może pomóc w razie potrzeby?")
row("weekend",r"\b(weekend|friday|saturday|sunday|monday|plans for tonight|free time|party)\b",r"\b(weekend|piatek|sobota|niedziela|poniedzialek|wolny czas|impreza|plany na wieczor)\b",
    "A little free time sounds great.|The weekend goes by way too fast.|A quiet evening can be nice too.|Plans don't always have to be exciting.|Time to recharge!",
    "Trochę wolnego brzmi super.|Weekend mija za szybko.|Spokojny wieczór też jest fajny.|Plany nie zawsze muszą być szalone.|Czas się zregenerować!",
    "Any plans?|Staying in or going out?|What's your ideal day off?",
    "Masz jakieś plany?|Zostajesz w domu czy wychodzisz?|Jak wygląda idealny wolny dzień?")
row("uncertain",r"^(idk|i don't know|i dont know|not sure|maybe|probably|i guess)[ !?.]*$",r"^(nie wiem|nwm|moze|chyba|raczej|nie jestem pewien|nie jestem pewna)[ !?.]*$",
    "Fair!|No rush.|That's okay.|We can figure it out.|Hard to choose sometimes.|Maybe!",
    "Spoko!|Bez pośpiechu.|Nie ma sprawy.|Możemy pomyśleć.|Czasem ciężko wybrać.|Może!","","")
row("preference",r"\b(i (love|like|prefer|enjoy|hate|don't like)|my fav(?:ourite|orite)?|i'm into)\b",r"\b(lubie|uwielbiam|wole|nie lubie|moj ulubion[yae]|moja ulubiona|interesuje sie)\b",
    "That's interesting.|I like hearing about people's tastes.|Fair enough.|Everyone has their own favourites.|What a conversation starter.",
    "Ciekawe.|Fajnie poznawać gust innych.|Rozumiem.|Każdy ma swoich ulubieńców.|Dobry temat do rozmowy.",
    "What do you like most about it?|How did you get into that?|What makes you feel that way?",
    "Co najbardziej Ci się w tym podoba?|Jak się to zaczęło?|Dlaczego tak myślisz?")

# Stable personalities. Each NPC keeps a voice; short messages may mirror the user's tone.
VOICES = ("casual","youth","warm","quiet","curious","playful","casual","youth")
PL_HINT = re.compile(r"\b(czesc|hej|siema|elo|witam|dzieki|tak|nie|jestem|mam|mialem|mialam|jak|co|czy|lubie|bardzo|moja|moj|u mnie|dzis|dobra|gram|wioska|wioski|osadnik|piosenka|chce|zdalem|zdalam|nudze|sorki|szkola|praca|slucham|uwielbiam|ogladam|fajnie|spoko|dokladnie|nara|dobranoc|powiedz|opowiedz|ktory|ktora|ile|dlaczego|kiedy|gdzie|moge|masz|twoj|twoja|jest|bylo|bylem|bylam|robisz|nie wiem)\b")
EN_HINT = re.compile(r"\b(the|i|i'm|im|you|your|are|what|how|my|hello|hey|yes|no|thanks|love|like|can|why|where|when|who|tell|good|bad|today|and|is|it|have|has|was|were|just|really|about)\b")
YOUTH_HINT = re.compile(r"\b(lol|lmao|fr|ngl|bro|bestie|omg|slay|bruh|wyd|hru|xd+|rel|essa|imo|idk|tbh)\b")
FACT = re.compile(r"\b(who (is|was)|what (is|are|was)|when (was|did|is)|where (is|was)|how (many|old|does)|why|explain|tell me a fact|trivia|kto|czym jest|co to|kiedy|gdzie|ile|dlaczego|wyjasnij)\b")
PREF = re.compile(r"\b(i (love|like|prefer|enjoy|hate|don't like)|my fav(?:ourite|orite)?|lubie|uwielbiam|wole|nie lubie|moj ulubion[yae]|moja ulubiona)\b")
FOLLOW = re.compile(r"^(tell me more|more|another one|really|why|how so|and then|go on|interesting|nice|cool|okay|ok|sure|serio|naprawde|dlaczego|opowiedz wiecej|wiecej|jeszcze|ciekawe|fajnie|super|okej|spoko)[ !?.]*$")
SENSITIVE = re.compile(r"\b(kill myself|suicide|end my life|hurt myself|chce sie zabic|chce umrzec|samobojstwo|zabic sie)\b")
# Ordinary phrases only; no generic slang on serious, factual or identity messages.
SERIOUS = {"sad","stress","bad_exam","identity","apology","bye","thanks","joke","confused","health","relationships"}
PREFIXES = {
 "en": {
  "casual": ("", "", "Oh, ", "Yeah, ", "Honestly, ", "Hmm, ", "Well, ", "You know, "),
  "youth": ("", "", "Ngl, ", "Lowkey, ", "Wait, ", "Okay but ", "Bro, ", "Omg, "),
  "warm": ("", "", "Aw, ", "Oh, ", "You know, ", "Well, "),
  "quiet": ("", "", "", "Hmm, ", "Well, "),
  "curious": ("", "", "Oh, ", "Hmm, ", "Interesting. "),
  "playful": ("", "", "Haha, ", "Okay, ", "Well, ", "Not gonna lie, "),
 },
 "pl": {
  "casual": ("", "", "O, ", "No, ", "W sumie ", "Hmm, ", "Szczerze, "),
  "youth": ("", "", "Ej, ", "No nie, ", "Serio, ", "Omg, ", "Dobra, ", "Ngl, "),
  "warm": ("", "", "O, ", "Wiesz, ", "No, "),
  "quiet": ("", "", "", "Hmm, ", "No, "),
  "curious": ("", "", "O, ", "Hmm, ", "Ciekawe. "),
  "playful": ("", "", "Haha, ", "Dobra, ", "No, "),
 }
}
TAILS = {"en": {"youth": ("","", " lol"," XD"," fr", " :D"), "playful": ("","", " haha"," :D", " XD"),
                "casual": ("","","", " :)", " haha"), "warm": ("","","", " :)")},
         "pl": {"youth": ("","", " XD"," haha"," serio", " :D"), "playful": ("","", " XD"," :D"," haha"),
                "casual": ("","","", " :)"," haha"), "warm": ("","","", " :)")}}
_priority=("identity","bye","thanks","apology","health","bad_exam","married_news","sad","stress","celebrate","birthday","tired","bored","happy","compliment","howare","greet","laugh","agree","disagree","confused","uncertain","joke")
ORDER = _priority + tuple(k for k in DATA if k not in _priority and k not in ("opinion","preference","unknown")) + ("opinion","preference","unknown")
TOPICAL = set(ORDER)-{"greet","bye","thanks","apology","bad_exam","celebrate","birthday","sad","stress","tired","bored","happy","howare","laugh","agree","disagree","confused","joke","identity","unknown"}

def language(text, memory):
    s=norm(text)
    pl=len(PL_HINT.findall(s)) + 2*bool(re.search(r"[ąćęłńóśźż]",text.casefold()))
    en=len(EN_HINT.findall(s))
    if pl>en: return "pl"
    if en>pl: return "en"
    return memory.get("lang","en")

def classify(s, lang):
    for k in ORDER:
        # match both for known words and game terms, prefer primary language
        en,pl,*_ = DATA[k]
        if (pl if lang=="pl" else en).search(s):
            return k
    # English game proper names are common even in Polish sentences.
    if lang=="pl":
        for k in ORDER:
            if k not in TOPICAL: continue
            if DATA[k][0].search(s):
                return k
    return "unknown"

def voice(name,s):
    n=int.from_bytes(hashlib.blake2s(name.casefold().encode(),digest_size=2).digest(),"big")
    v=VOICES[n%len(VOICES)]
    if YOUTH_HINT.search(s) and v in ("casual","playful"): return "youth"
    return v

def limited(*parts):
    out=""
    for part in parts:
        part=" ".join(str(part).split())
        if not part: continue
        candidate=(out+" "+part).strip()
        if len(candidate.encode("utf-8"))<=159:
            out=candidate
        elif not out:
            # Preserve UTF-8 and words if an old factual answer is too long.
            raw=part.encode("utf-8")[:159].decode("utf-8","ignore")
            out=raw.rsplit(" ",1)[0].rstrip(",;:") + "." if " " in raw else raw
    return out or "?"

def pick(seq,rng): return rng.choice(seq) if seq else ""

def render(key,lang,name,s,rng,secondary=False,previous="unknown",memory=None):
    _,_,en,pl,eq,pq=DATA[key]
    reactions,questions=(pl,pq) if lang=="pl" else (en,eq)
    v=voice(name,s)
    line=pick(reactions,rng).format(name=name)
    # When a person asks for clarification or says yes/no, use preceding topic.
    if key in ("agree","disagree","confused","laugh") and previous in TOPICAL and rng.random()<.65:
        questions=DATA[previous][5 if lang=="pl" else 4]
    # Preference and factual questions shouldn't get a mismatched generic opening.
    if key in TOPICAL and PREF.search(s):
        choices=("Nice!", "Good taste.", "I get the appeal.", "Love that.", "That's fair.") if lang=="en" else ("Super!", "Dobry gust.", "Rozumiem ten wybór.", "Fajnie!", "No i git.")
        if "hate" in s or "don't like" in s or "nie lubie" in s:
            choices=("Fair enough.", "Not for everyone.", "Different tastes.") if lang=="en" else ("Rozumiem.", "Nie każdemu podchodzi.", "Każdy ma inny gust.")
            line=pick(choices,rng)
        elif rng.random()<.55: line=pick(choices,rng)
    if key not in SERIOUS and key in TOPICAL and not FACT.search(s) and rng.random()<.45:
        pre=pick(PREFIXES[lang][v],rng)
        if pre:
            # Capitalization stays intact for names, I and abbreviations.
            if pre.endswith((" ",", ")) and line and not line.startswith(("I ","I'm","Ari","Woodland","Riverside","Mountains","Village Life","NPC")) and pre.strip()[-1:]!=".":
                line=line[0].lower()+line[1:]
            line=pre+line
    if key not in SERIOUS and key not in ("unknown","sad","stress","bad_exam","tired","disagree","uncertain","celebrate","married_news","birthday","happy","compliment") and rng.random()<.33:
        tail=pick(TAILS[lang].get(v,("",)),rng)
        if tail: line=line.rstrip(".")+tail
    # A group conversation should not end with three identical interrogations.
    rate=.70 if not secondary else .27
    if v=="quiet": rate*=.60
    if v=="curious": rate=min(.95,rate+.18)
    if key=="unknown": rate=.45
    if key in ("greet","howare"): rate=.90 if not secondary else .35
    question=pick(questions,rng) if questions and rng.random()<rate else ""
    if memory is not None and question==memory.get("last_question"): question=""
    if memory is not None and question: memory["last_question"]=question
    if v=="youth" and key not in SERIOUS and rng.random()<.30 and not FACT.search(s):
        if line and not line.startswith(("I ","I'm","Ari","Woodland","Riverside","Mountains","Village Life","NPC","LECIMY","LET'S GO")):
            line=line[0].lower()+line[1:]
        if question and not question.startswith(("I ","Ari","Woodland","Riverside","Mountains","Village Life")):
            question=question[0].lower()+question[1:]
    return limited(line,question)

def reply(text,topic,record,name,rng,session,index,legacy_answer,expanded,specific,extra):
    memory=session.setdefault("conversation_v33",{})
    s=norm(text)
    lang=language(text,memory)
    prior=memory.get("subject",memory.get("intent","unknown"))
    # Keep one conversation context per player turn, not per responding NPC.
    if memory.get("turn")!=session.get("seq"):
        key=classify(s,lang)
        # A plain follow-up continues an actual topic; new unrelated content does not.
        if key=="unknown" and FOLLOW.fullmatch(s) and memory.get("subject") in TOPICAL: key=memory["subject"]
        if key in TOPICAL and key not in ("unknown","opinion","preference"): memory["subject"]=key
        if topic in expanded and norm(expanded[topic][1]) in s: memory["named_topic"]=topic
        elif topic in extra and norm(extra[topic][1]) in s: memory["named_topic"]=topic
        elif key in TOPICAL and not FOLLOW.fullmatch(s): memory.pop("named_topic",None)
        memory.update(turn=session.get("seq"),lang=lang,intent=key,previous=prior)
    else:
        key=memory["intent"]
        prior=memory.get("previous","unknown")
    if FOLLOW.fullmatch(s) and memory.get("named_topic"):
        named=memory["named_topic"]
        if lang=="en" and named in expanded:
            category,label,facts,question=expanded[named]
            candidates=[f for f in facts if not any(f in recent for recent in session.get("recent",()))]
            if candidates: return limited(pick(candidates,rng))
            return limited(question if index==0 else pick(facts,rng))
        if lang=="en" and named in extra:
            cat,label,fact,qs=extra[named]
            return limited(pick(qs,rng) or fact or "What else interests you about that?")
    if SENSITIVE.search(s):
        return limited("Please tell someone you trust how you're feeling. If you're in danger, contact local emergency help." if lang=="en" else "Powiedz zaufanej osobie, co czujesz. Jeśli grozi Ci niebezpieczeństwo, skontaktuj się z pomocą alarmową.")
    # Real NPC stats, not fabricated facts. Keep the existing village data format.
    if record and re.search(r"\b(your level|what level|which level|how many villagers|how many residents|jaki (masz )?(lvl|level|poziom)|ile (masz )?osadnikow|ile (masz )?ludzi)\b",s):
        if "level" in record and "people" in record:
            a,b=record["level"],len(record["people"])
            return limited(f"My village is level {a} and has {b} villagers." if lang=="en" else f"Moja wioska ma poziom {a} i {b} osadników.")
    # Existing verified, specific answers retained; only trigger on the actual question.
    if lang=="en" and FACT.search(s) and not re.search(r"\b(your fav(?:ourite|orite)?|do you like)\b",s) and topic in expanded and key not in SERIOUS:
        for pattern,answer in specific.get(topic,()):
            if pattern.search(s): return limited(answer)
        # If the question is open-ended, provide one known fact; don't imply an exact answer.
        if re.search(r"\b(tell me about|what is|who is|facts?|trivia)\b",s):
            return limited(pick(expanded[topic][2],rng))
    if lang=="en" and key in ("unknown","music","gaming","film","travel","tech","preference") and topic in expanded and not FOLLOW.fullmatch(s):
        category,label,facts,question=expanded[topic]
        if norm(label) in s:
            if rng.random()<.45 and not PREF.search(s): return limited(pick(facts,rng),question if index==0 else "")
            if PREF.search(s): return limited(pick(("Nice!", "Good taste.", "I get the appeal."),rng),question if index==0 else "")
            return limited(question if index==0 else pick(facts,rng))
    if lang=="en" and key in ("unknown","music","gaming","film","travel","tech","preference") and topic in extra and not FOLLOW.fullmatch(s):
        cat,label,fact,qs=extra[topic]
        # Named topics need an explicit mention, not a stale topic carried from a past turn.
        if norm(label) in s:
            if fact and FACT.search(s): return limited(fact)
            if fact and rng.random()<.30: return limited(fact,pick(qs,rng))
            return limited(pick(qs,rng) if qs else "What do you like about that?")
    if key=="ariana" and lang=="en" and FACT.search(s):
        for pattern,answer in specific.get("topic:ariana grande",()):
            if pattern.search(s): return limited(answer)
    # Direct questions for which there is no verified answer should not be answered with random trivia.
    if FACT.search(s) and key=="unknown" and not FOLLOW.fullmatch(s):
        return pick(("I'm not sure about that one. What do you think?","I don't have that fact in my offline notes.","I wish I knew the answer to that!"),rng) if lang=="en" else pick(("Nie znam odpowiedzi na to pytanie.","Nie mam tego w swoich notatkach offline.","Nie jestem pewien. Co o tym myślisz?"),rng)
    return render(key,lang,name,s,rng,index>0,prior,memory)
