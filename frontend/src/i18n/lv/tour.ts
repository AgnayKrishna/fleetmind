// Latvian: needs a native-speaker check
import type { tour as EN } from '../en/tour.ts'

export const tour: typeof EN = {
  label: 'Demonstrācijas tūre', step: (i, n) => `Demonstrācijas tūre · ${i} no ${n}`, total: min => `Kopā apmēram ${min} minūtes`,
  end: 'Beigt tūri', next: 'Tālāk', say: 'Sakiet:', withinLimits: 'visi limiti ievēroti',
  live: {
    title: 'Autoparks tiešraidē ar MI komandu',
    body: '30 kravas auto un furgoni brauc pa Latviju, simulēti minūti pa minūtei. MI aģentu komanda piešķir pasūtījumus, maina maršrutus un plāno degvielu un servisu; cilvēki izlemj svarīgāko.',
    say: '“Šis ir vadības centrs. Viss, ko redzat, kustas tiešraidē.”',
  },
  person: {
    title: 'Tikai tas, kam vajag cilvēku',
    body: 'Kreisajā pusē sadaļā “Jāizlemj jums” ir tikai lēmumi cilvēkam, katram viena poga. Mazas izmaiņas ar nelielu risku MI komanda izpilda un pieraksta, tāpēc nevienam nav jāvēro katrs auto.',
    say: '“Vadītājs redz izņēmumus, nevis visu autoparku.”',
  },
  hours: {
    title: 'Braukšanas laika palīgs',
    body: 'ES noteikumi 561/2006: pārtraukums pēc 4 h 30 braukšanas, 9 h dienā (10 h divreiz nedēļā), 56 h nedēļā, 90 h divās nedēļās, dienas un nedēļas atpūta.',
    shown: (v, driver, state) => `Redzams ${v} (${driver}): ${state}`,
    never: 'Plānojot šie limiti nekad netiek pārsniegti.',
    say: '“FleetMind brīdina, pirms vadītājam beidzas stundas, nevis pēc tam.”',
  },
  money: {
    title: 'Pasūtījumi, un kuri no tiem nes zaudējumus',
    noPrices: 'Cenas un peļņu redz tikai uzņēmuma administrators; dispečeri un viesi redz pasūtījumus, bet ne naudu. Administratora skatā katra pasūtījuma cena tiek salīdzināta ar izmaksām, un atzīmēti tie, kas nes zaudējumus.',
    body: 'Uzņēmuma administrators redz katra pasūtījuma cenu pret izmaksām: degviela, vadītāja laiks un ceļa nodevas.',
    sample: 'Baltic Wood pasūtījuma (paraugs) cena ir zemāka par izmaksām, tāpēc tas ir atzīmēts kā zaudējumus nesošs.',
    noSample: 'Pasūtījumi, kuru cena ir zemāka par izmaksām, ir atzīmēti kā zaudējumus nesoši.',
    quote: 'Cenas aprēķins dod cenu, kas saglabā peļņu.',
    say: '“Katru pasūtījumu salīdzinām ar to, cik tas mums tiešām maksā.”',
  },
  email: {
    title: 'Pasūtījums no e-pasta',
    body: 'Ielīmēts klienta e-pasts (paraugs). Vienkārši noteikumi bez maksas MI nolasa vietas, svaru, kravu, termiņu un klientu angļu, latviešu vai krievu valodā. Nekas netiek izveidots, kamēr cilvēks nenospiež “Izveidot pasūtījumu”.',
    look: 'Ielīmējiet klienta e-pastu angļu, latviešu vai krievu valodā, un FleetMind aizpildīs pasūtījuma melnrakstu. Nekas netiek izveidots, kamēr cilvēks to nav pārbaudījis. (Viesi var tikai skatīties, tāpēc logs šeit paliek aizvērts.)',
    say: '“No klienta e-pasta līdz pārbaudītam pasūtījumam dažās sekundēs.”',
  },
  breakdown: {
    title: 'Kas būtu, ja auto salūztu?', one: id => `Salūzt ${id}`, any: 'Salūzt kravas auto',
    body: 'izmēģināts šodienas kopijā: kuras piegādes kavēsies un cik tas maksās (remonts, vilkšana, līgumsodi). Īstenībā nekas nemainās.',
    say: '“Sliktu dienu varam izmēģināt, pirms tā pienāk.”',
  },
  undo: {
    title: 'Atsaukšana māca komandu',
    body: 'Viss, ko MI komanda izdarīja pati, ir sarakstā ar pogu “Atsaukt”. FleetMind pajautā iemeslu un to atceras; nākamreiz aģenti šos iemeslus izlasa. “Vispirms jautāt man” šādus lēmumus turpmāk nodod apstiprināšanai.',
    say: '“Noteicēji paliek cilvēki, un sistēma no viņiem mācās.”',
  },
  real: {
    title: 'Kas ir īsts un kas ir paraugs',
    body: 'Īsts: maršrutu pakalpojumi, ES braukšanas laika noteikumi, lēmumu noteikumi un drošības pārbaudes. Paraugs: autoparks un tā kustība, klienti, cenas un uzpildes stacijas. Nākamais solis ir pieslēgt īstas GPS ierīces un pasūtījumus.',
    say: '“Vai ir jautājumi?”',
  },
}
