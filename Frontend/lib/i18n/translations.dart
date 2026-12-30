class AppLanguage {
  final String code;
  final String nativeName;
  final String englishName;
  final String speechLocale;

  const AppLanguage({
    required this.code,
    required this.nativeName,
    required this.englishName,
    required this.speechLocale,
  });
}

const List<AppLanguage> supportedLanguages = [
  AppLanguage(
      code: 'en',
      nativeName: 'English',
      englishName: 'English',
      speechLocale: 'en_IN'),
  AppLanguage(
      code: 'ml',
      nativeName: 'മലയാളം',
      englishName: 'Malayalam',
      speechLocale: 'ml_IN'),
  AppLanguage(
      code: 'ta',
      nativeName: 'தமிழ்',
      englishName: 'Tamil',
      speechLocale: 'ta_IN'),
  AppLanguage(
      code: 'kn',
      nativeName: 'ಕನ್ನಡ',
      englishName: 'Kannada',
      speechLocale: 'kn_IN'),
  AppLanguage(
      code: 'te',
      nativeName: 'తెలుగు',
      englishName: 'Telugu',
      speechLocale: 'te_IN'),
  AppLanguage(
      code: 'hi',
      nativeName: 'हिन्दी',
      englishName: 'Hindi',
      speechLocale: 'hi_IN'),
  AppLanguage(
      code: 'mr',
      nativeName: 'मराठी',
      englishName: 'Marathi',
      speechLocale: 'mr_IN'),
  AppLanguage(
      code: 'gu',
      nativeName: 'ગુજરાતી',
      englishName: 'Gujarati',
      speechLocale: 'gu_IN'),
  AppLanguage(
      code: 'bn',
      nativeName: 'বাংলা',
      englishName: 'Bengali',
      speechLocale: 'bn_IN'),
  AppLanguage(
      code: 'pa',
      nativeName: 'ਪੰਜਾਬੀ',
      englishName: 'Punjabi',
      speechLocale: 'pa_IN'),
  AppLanguage(
      code: 'or',
      nativeName: 'ଓଡ଼ିଆ',
      englishName: 'Odia',
      speechLocale: 'or_IN'),
  AppLanguage(
      code: 'as',
      nativeName: 'অসমীয়া',
      englishName: 'Assamese',
      speechLocale: 'as_IN'),
  AppLanguage(
      code: 'ur',
      nativeName: 'اردو',
      englishName: 'Urdu',
      speechLocale: 'ur_IN'),
  AppLanguage(
      code: 'ks',
      nativeName: 'कॉशुर',
      englishName: 'Kashmiri',
      speechLocale: 'ks_IN'),
  AppLanguage(
      code: 'kok',
      nativeName: 'कोंकणी',
      englishName: 'Konkani',
      speechLocale: 'kok_IN'),
  AppLanguage(
      code: 'doi',
      nativeName: 'डोगरी',
      englishName: 'Dogri',
      speechLocale: 'doi_IN'),
  AppLanguage(
      code: 'mni',
      nativeName: 'মৈতৈলোন্',
      englishName: 'Manipuri (Meitei)',
      speechLocale: 'mni_IN'),
  AppLanguage(
      code: 'brx',
      nativeName: 'बड़ो',
      englishName: 'Bodo',
      speechLocale: 'brx_IN'),
  AppLanguage(
      code: 'sa',
      nativeName: 'संस्कृतम्',
      englishName: 'Sanskrit',
      speechLocale: 'sa_IN'),
  AppLanguage(
      code: 'sat',
      nativeName: 'ᱥᱟᱱᱛᱟᱲᱤ',
      englishName: 'Santali',
      speechLocale: 'sat_IN'),
  AppLanguage(
      code: 'mai',
      nativeName: 'मैथिली',
      englishName: 'Maithili',
      speechLocale: 'mai_IN'),
  AppLanguage(
      code: 'ne',
      nativeName: 'नेपाली',
      englishName: 'Nepali',
      speechLocale: 'ne_IN'),
  AppLanguage(
      code: 'sd',
      nativeName: 'सिन्धी',
      englishName: 'Sindhi',
      speechLocale: 'sd_IN'),
];

const List<String> scheduledIndianLanguageCodes = [
  'as',
  'bn',
  'brx',
  'doi',
  'gu',
  'hi',
  'kn',
  'ks',
  'kok',
  'mai',
  'ml',
  'mni',
  'mr',
  'ne',
  'or',
  'pa',
  'sa',
  'sat',
  'sd',
  'ta',
  'te',
  'ur',
];

class AppStrings {
  final String appName;
  final String market;
  final String weather;
  final String schemes;
  final String home;
  final String petrol;
  final String diesel;
  final String readPage;
  final String speakNow;
  final String planning;
  final String seedsSowed;
  final String extraFieldIncome;
  final String aiCopilot;
  final String researchModel;
  final String whatIfSim;
  final String listen;
  final String stop;
  final String acres;

  const AppStrings({
    required this.appName,
    required this.market,
    required this.weather,
    required this.schemes,
    required this.home,
    required this.petrol,
    required this.diesel,
    required this.readPage,
    required this.speakNow,
    required this.planning,
    required this.seedsSowed,
    required this.extraFieldIncome,
    required this.aiCopilot,
    required this.researchModel,
    required this.whatIfSim,
    required this.listen,
    required this.stop,
    required this.acres,
  });
}

const Map<String, AppStrings> _stringsByLang = {
  'en': AppStrings(
    appName: 'Agry-Key',
    market: 'Market & Fuel',
    weather: 'Live Weather',
    schemes: 'Govt Schemes',
    home: 'Home',
    petrol: 'Petrol',
    diesel: 'Diesel',
    readPage: 'Read Page',
    speakNow: 'Speak to Agry-Key',
    planning: 'Planning',
    seedsSowed: 'Seeds Sowed',
    extraFieldIncome: 'Extra Field Income',
    aiCopilot: 'AI Co-Pilot',
    researchModel: 'Research Model',
    whatIfSim: 'What-If',
    listen: 'Listen',
    stop: 'Stop',
    acres: 'acres',
  ),
  'ml': AppStrings(
    appName: 'അഗ്രി-കീ',
    market: 'വിപണിയും ഇന്ധനവും',
    weather: 'കാലാവസ്ഥ',
    schemes: 'സർക്കാർ പദ്ധതികൾ',
    home: 'ഹോം',
    petrol: 'പെട്രോൾ',
    diesel: 'ഡീസൽ',
    readPage: 'പേജ് വായിക്കൂ',
    speakNow: 'സംസാരിക്കൂ',
    planning: 'ആസൂത്രണം',
    seedsSowed: 'വിത്ത് വിതച്ചു',
    extraFieldIncome: 'അധിക വരുമാനം',
    aiCopilot: 'AI സഹായി',
    researchModel: 'ഗവേഷണ മോഡൽ',
    whatIfSim: 'സിമുലേറ്റർ',
    listen: 'കേൾക്കുക',
    stop: 'നിർത്തുക',
    acres: 'ഏക്കർ',
  ),
  'hi': AppStrings(
    appName: 'एग्री-की',
    market: 'मंडी व ईंधन',
    weather: 'लाइव मौसम',
    schemes: 'सरकारी योजनाएं',
    home: 'होम',
    petrol: 'पेट्रोल',
    diesel: 'डीज़ल',
    readPage: 'पेज सुनें',
    speakNow: 'बोलें',
    planning: 'योजना',
    seedsSowed: 'बुवाई हो गई',
    extraFieldIncome: 'अतिरिक्त आय',
    aiCopilot: 'AI को-पायलट',
    researchModel: 'रिसर्च मॉडल',
    whatIfSim: 'सिमुलेटर',
    listen: 'सुनें',
    stop: 'रोकें',
    acres: 'एकड़',
  ),
  'ta': AppStrings(
    appName: 'அக்ரி-கீ',
    market: 'சந்தை & எரிபொருள்',
    weather: 'நேரலை வானிலை',
    schemes: 'அரசு திட்டங்கள்',
    home: 'முகப்பு',
    petrol: 'பெட்ரோல்',
    diesel: 'டீசல்',
    readPage: 'பக்கம் கேள்',
    speakNow: 'பேசுங்கள்',
    planning: 'திட்டமிடல்',
    seedsSowed: 'விதைத்தது',
    extraFieldIncome: 'கூடுதல் வருமானம்',
    aiCopilot: 'AI உதவியாளர்',
    researchModel: 'ஆராய்ச்சி மாதிரி',
    whatIfSim: 'சிமுலேட்டர்',
    listen: 'கேள்',
    stop: 'நிறுத்து',
    acres: 'ஏக்கர்',
  ),
  'kn': AppStrings(
    appName: 'ಅಗ್ರಿ-ಕೀ',
    market: 'ಮಾರುಕಟ್ಟೆ ಮತ್ತು ಇಂಧನ',
    weather: 'ನೇರ ಹವಾಮಾನ',
    schemes: 'ಸರ್ಕಾರಿ ಯೋಜನೆಗಳು',
    home: 'ಮುಖಪುಟ',
    petrol: 'ಪೆಟ್ರೋಲ್',
    diesel: 'ಡೀಸೆಲ್',
    readPage: 'ಪುಟ ಕೇಳಿ',
    speakNow: 'ಮಾತನಾಡಿ',
    planning: 'ಯೋಜನೆ',
    seedsSowed: 'ಬೀಜ ಬಿತ್ತಲಾಗಿದೆ',
    extraFieldIncome: 'ಹೆಚ್ಚುವರಿ ಆದಾಯ',
    aiCopilot: 'AI ಸಹಾಯಕ',
    researchModel: 'ಸಂಶೋಧನಾ ಮಾದರಿ',
    whatIfSim: 'ಸಿಮ್ಯುಲೇಟರ್',
    listen: 'ಕೇಳಿ',
    stop: 'ನಿಲ್ಲಿಸಿ',
    acres: 'ಎಕರೆ',
  ),
  'te': AppStrings(
    appName: 'అగ్రి-కీ',
    market: 'మార్కెట్ & ఇంధనం',
    weather: 'లైవ్ వాతావరణం',
    schemes: 'ప్రభుత్వ పథకాలు',
    home: 'హోమ్',
    petrol: 'పెట్రోల్',
    diesel: 'డీజిల్',
    readPage: 'పేజీ వినండి',
    speakNow: 'మాట్లాడండి',
    planning: 'ప్రణాళిక',
    seedsSowed: 'విత్తనాలు నాటారు',
    extraFieldIncome: 'అదనపు ఆదాయం',
    aiCopilot: 'AI సహాయకుడు',
    researchModel: 'పరిశోధన మోడల్',
    whatIfSim: 'సిమ్యులేటర్',
    listen: 'వినండి',
    stop: 'ఆపండి',
    acres: 'ఎకరాలు',
  ),
  'mr': AppStrings(
    appName: 'अ‍ॅग्री-की',
    market: 'बाजारभाव व इंधन',
    weather: 'थेट हवामान',
    schemes: 'शासकीय योजना',
    home: 'मुख्यपृष्ठ',
    petrol: 'पेट्रोल',
    diesel: 'डिझेल',
    readPage: 'पृष्ठ ऐका',
    speakNow: 'बोला',
    planning: 'नियोजन',
    seedsSowed: 'पेरणी झाली',
    extraFieldIncome: 'अतिरिक्त उत्पन्न',
    aiCopilot: 'AI सहाय्यक',
    researchModel: 'संशोधन मॉडेल',
    whatIfSim: 'सिम्युलेटर',
    listen: 'ऐका',
    stop: 'थांबवा',
    acres: 'एकर',
  ),
  'gu': AppStrings(
    appName: 'એગ્રી-કી',
    market: 'બજાર અને ઈંધણ',
    weather: 'લાઈવ હવામાન',
    schemes: 'સરકારી યોજનાઓ',
    home: 'હોમ',
    petrol: 'પેટ્રોલ',
    diesel: 'ડીઝલ',
    readPage: 'પેજ સાંભળો',
    speakNow: 'બોલો',
    planning: 'આયોજન',
    seedsSowed: 'વાવેતર થયું',
    extraFieldIncome: 'વધારાની આવક',
    aiCopilot: 'AI સહાયક',
    researchModel: 'સંશોધન મોડલ',
    whatIfSim: 'સિમ્યુલેટર',
    listen: 'સાંભળો',
    stop: 'રોકો',
    acres: 'એકર',
  ),
  'bn': AppStrings(
    appName: 'অ্যাগ্রি-কি',
    market: 'বাজার ও জ্বালানি',
    weather: 'লাইভ আবহাওয়া',
    schemes: 'সরকারি প্রকল্প',
    home: 'হোম',
    petrol: 'পেট্রোল',
    diesel: 'ডিজেল',
    readPage: 'পৃষ্ঠা শুনুন',
    speakNow: 'বলুন',
    planning: 'পরিকল্পনা',
    seedsSowed: 'বীজ বপন হয়েছে',
    extraFieldIncome: 'অতিরিক্ত আয়',
    aiCopilot: 'AI সহায়ক',
    researchModel: 'গবেষণা মডেল',
    whatIfSim: 'সিমুলেটর',
    listen: 'শুনুন',
    stop: 'থামুন',
    acres: 'একর',
  ),
  'pa': AppStrings(
    appName: 'ਐਗਰੀ-ਕੀ',
    market: 'ਮੰਡੀ ਅਤੇ ਬਾਲਣ',
    weather: 'ਲਾਈਵ ਮੌਸਮ',
    schemes: 'ਸਰਕਾਰੀ ਸਕੀਮਾਂ',
    home: 'ਹੋਮ',
    petrol: 'ਪੈਟਰੋਲ',
    diesel: 'ਡੀਜ਼ਲ',
    readPage: 'ਪੇਜ ਸੁਣੋ',
    speakNow: 'ਬੋਲੋ',
    planning: 'ਯੋਜਨਾ',
    seedsSowed: 'ਬਿਜਾਈ ਹੋ ਗਈ',
    extraFieldIncome: 'ਵਾਧੂ ਆਮਦਨ',
    aiCopilot: 'AI ਸਹਾਇਕ',
    researchModel: 'ਖੋਜ ਮਾਡਲ',
    whatIfSim: 'ਸਿਮੂਲੇਟਰ',
    listen: 'ਸੁਣੋ',
    stop: 'ਰੋਕੋ',
    acres: 'ਏਕੜ',
  ),
  'or': AppStrings(
    appName: 'ଅଗ୍ରି-କି',
    market: 'ବଜାର ଓ ଇନ୍ଧନ',
    weather: 'ଲାଇଭ୍ ପାଣିପାଗ',
    schemes: 'ସରକାରୀ ଯୋଜନା',
    home: 'ହୋମ୍',
    petrol: 'ପେଟ୍ରୋଲ୍',
    diesel: 'ଡିଜେଲ୍',
    readPage: 'ପୃଷ୍ଠା ଶୁଣନ୍ତୁ',
    speakNow: 'କୁହନ୍ତୁ',
    planning: 'ଯୋଜନା',
    seedsSowed: 'ବିହନ ବୁଣା ହୋଇଛି',
    extraFieldIncome: 'ଅତିରିକ୍ତ ଆୟ',
    aiCopilot: 'AI ସହାୟକ',
    researchModel: 'ଗବେଷଣା ମଡେଲ୍',
    whatIfSim: 'ସିମୁଲେଟର୍',
    listen: 'ଶୁଣନ୍ତୁ',
    stop: 'ବନ୍ଦ କରନ୍ତୁ',
    acres: 'ଏକର',
  ),
};

AppStrings stringsFor(String code) =>
    _stringsByLang[code] ?? _stringsByLang['en']!;

String speechLocaleFor(String code) {
  final key = code.trim().toLowerCase().replaceAll('-', '_');
  for (final l in supportedLanguages) {
    if (l.code == key ||
        l.englishName.toLowerCase() == key ||
        l.speechLocale.toLowerCase() == key ||
        l.nativeName == code.trim() ||
        (l.code == 'mni' && key == 'manipuri')) {
      return l.speechLocale;
    }
  }
  return 'en_IN';
}
