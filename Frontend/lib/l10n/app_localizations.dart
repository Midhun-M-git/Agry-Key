import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';

/// Supported application locales
class AppLocalizations {
  final Locale locale;

  AppLocalizations(this.locale);

  static const List<Locale> supportedLocales = [
    Locale('en'),
    Locale('ml'),
    Locale('ta'),
    Locale('kn'),
    Locale('te'),
    Locale('hi'),
    Locale('mr'),
    Locale('gu'),
    Locale('bn'),
    Locale('pa'),
    Locale('or'),
    Locale('as'),
    Locale('ur'),
    Locale('ks'),
    Locale('kok'),
    Locale('doi'),
    Locale('mni'),
    Locale('brx'),
    Locale('sa'),
    Locale('sat'),
    Locale('mai'),
    Locale('ne'),
  ];

  static AppLocalizations of(BuildContext context) {
    return Localizations.of<AppLocalizations>(context, AppLocalizations) ??
        AppLocalizations(const Locale('en'));
  }

  static const LocalizationsDelegate<AppLocalizations> delegate =
      _AppLocalizationsDelegate();

  bool get isMalayalam => locale.languageCode == 'ml';

  // --- App General ---
  String get appTitle => isMalayalam ? 'അഗ്രി-കീ' : 'Agry-Key';
  String get appSubtitle =>
      isMalayalam ? 'സ്മാർട്ട് കാർഷിക സഹായി' : 'Smart Agriculture Companion';
  String get aiAssistantName => isMalayalam ? 'അഗ്രി-കീ AI' : 'Agry-Key AI';

  // --- Navigation & Core Sections ---
  String get navHome => isMalayalam ? 'ഡാഷ്‌ബോർഡ്' : 'Dashboard';
  String get navMarket => isMalayalam ? 'മാർക്കറ്റ്' : 'Market';
  String get navSchemes => isMalayalam ? 'പദ്ധതികൾ' : 'Schemes';
  String get navCommunity => isMalayalam ? 'കൂട്ടായ്മ' : 'Community';
  String get navWeather => isMalayalam ? 'കാലാവസ്ഥ' : 'Weather';
  String get navAlerts => isMalayalam ? 'അറിയിപ്പുകൾ' : 'Alerts';
  String get navCropPlanner =>
      isMalayalam ? 'വിള വരുമാന പ്ലാനർ' : 'Crop Income Planner';
  String get navSettings => isMalayalam ? 'ക്രമീകരണങ്ങൾ' : 'Settings';
  String get navProfile => isMalayalam ? 'പ്രൊഫൈൽ' : 'Profile';
  String get navBack => isMalayalam ? 'പിന്നോട്ട്' : 'Back';

  // --- Actions ---
  String get actionSearch => isMalayalam ? 'തിരയുക...' : 'Search...';
  String get actionFilter => isMalayalam ? 'ഫിൽട്ടർ' : 'Filter';
  String get actionRefresh => isMalayalam ? 'പുതുക്കുക' : 'Refresh';
  String get actionSave => isMalayalam ? 'സംരക്ഷിക്കുക' : 'Save';
  String get actionCancel => isMalayalam ? 'റദ്ദാക്കുക' : 'Cancel';
  String get actionConfirm => isMalayalam ? 'സ്ഥിരീകരിക്കുക' : 'Confirm';
  String get actionClose => isMalayalam ? 'അടയ്ക്കുക' : 'Close';
  String get actionViewDetails =>
      isMalayalam ? 'വിശദാംശങ്ങൾ കാണുക' : 'View Details';
  String get actionApply => isMalayalam ? 'അപേക്ഷിക്കുക' : 'Apply';
  String get actionPost => isMalayalam ? 'പങ്കുവെക്കുക' : 'Post';
  String get actionCalculate => isMalayalam ? 'കണക്കാക്കുക' : 'Calculate';
  String get actionRetry => isMalayalam ? 'വീണ്ടും ശ്രമിക്കുക' : 'Retry';
  String get actionOpenOfficialPortal =>
      isMalayalam ? 'ഔദ്യോഗിക പോർട്ടൽ സന്ദർശിക്കുക' : 'Visit Official Portal';

  // --- Market & Mandi ---
  String get marketTitle => isMalayalam ? 'വിപണി നിരക്കുകൾ' : 'Market Prices';
  String get marketSubtitle => isMalayalam
      ? 'ഔദ്യോഗിക അഗ്മാർക്ക്നെറ്റ് (Agmarknet) ഡാറ്റ'
      : 'Official Agmarknet Mandi Rates';
  String get marketSearchHint =>
      isMalayalam ? 'വിളയോ ചന്തയോ തിരയുക...' : 'Search commodity or mandi...';
  String get marketCommodity => isMalayalam ? 'വിള' : 'Commodity';
  String get marketMandi => isMalayalam ? 'വിപണി / ചന്ത' : 'Market / Mandi';
  String get marketDistrict => isMalayalam ? 'ജില്ല' : 'District';
  String get marketModalPrice => isMalayalam ? 'ശരാശരി വില' : 'Modal Price';
  String get marketMinPrice => isMalayalam ? 'കുറഞ്ഞ വില' : 'Min Price';
  String get marketMaxPrice => isMalayalam ? 'കൂടിയ വില' : 'Max Price';
  String get marketPriceUnit => isMalayalam ? 'ക്വിന്റലിന്' : 'per quintal';
  String get marketPriceUnavailable => isMalayalam
      ? 'ഈ ജില്ലയിൽ ഈ വിളയ്ക്ക് നിലവിലെ വിപണി വില ലഭ്യമല്ല'
      : 'No market price available for this commodity in this district';
  String get marketSourceLabel =>
      isMalayalam ? 'ഉറവിടം: അഗ്മാർക്ക്നെറ്റ്' : 'Source: Agmarknet';
  String get marketplaceTitle => isMalayalam ? 'ചന്തസ്ഥലം' : 'Marketplace';
  String get marketplaceBuyProduce =>
      isMalayalam ? 'വിളകൾ വാങ്ങുക' : 'Buy Produce';
  String get marketplaceSellProduce =>
      isMalayalam ? 'വിളകൾ വിൽക്കുക' : 'Sell Produce';

  // --- Government Schemes ---
  String get schemesTitle =>
      isMalayalam ? 'സർക്കാർ പദ്ധതികൾ' : 'Government Schemes';
  String get schemesSubtitle => isMalayalam
      ? 'കേന്ദ്ര - സംസ്ഥാന കർഷക ക്ഷേമ പദ്ധതികൾ'
      : 'Central & State Farmer Welfare Schemes';
  String get schemesSearchHint => isMalayalam
      ? 'പദ്ധതിയുടെ പേര് തിരയുക...'
      : 'Search scheme name or code...';
  String get schemesCentral =>
      isMalayalam ? 'കേന്ദ്ര പദ്ധതി' : 'Central Scheme';
  String get schemesState => isMalayalam ? 'സംസ്ഥാന പദ്ധതി' : 'State Scheme';
  String get schemesEligibility =>
      isMalayalam ? 'അർഹത മാനദണ്ഡങ്ങൾ' : 'Eligibility Criteria';
  String get schemesBenefits =>
      isMalayalam ? 'ലഭിക്കുന്ന ആനുകൂല്യങ്ങൾ' : 'Benefits';
  String get schemesApplicationProcess =>
      isMalayalam ? 'അപേക്ഷിക്കേണ്ട വിധം' : 'Application Process';
  String get schemesDocuments =>
      isMalayalam ? 'ആവശ്യമായ രേഖകൾ' : 'Required Documents';
  String get schemesVerifiedBadge =>
      isMalayalam ? 'പരിശോധിച്ച് ഉറപ്പാക്കിയത്' : 'Verified by Official Portal';
  String get schemesUnverifiedBadge =>
      isMalayalam ? 'പരിശോധന പുരോഗമിക്കുന്നു' : 'Pending Official Verification';
  String get schemesLastChecked =>
      isMalayalam ? 'അവസാനം പരിശോധിച്ചത്' : 'Last Checked';
  String get schemesTranslationUnavailableNote => isMalayalam
      ? 'കുറിപ്പ്: ഈ പദ്ധതിയുടെ മലയാള പരിഭാഷ നിലവിൽ ലഭ്യമല്ല. ഔദ്യോഗിക വിവരങ്ങൾ ഇംഗ്ലീഷിൽ നൽകിയിരിക്കുന്നു.'
      : 'Note: Full local translation is in review. Official verified details shown in English.';

  // --- Community ---
  String get communityTitle =>
      isMalayalam ? 'കർഷക കൂട്ടായ്മ' : 'Farmer Community';
  String get communitySubtitle => isMalayalam
      ? 'അറിവുകളും അനുഭവങ്ങളും പരസ്പരം പങ്കുവെക്കാം'
      : 'Share knowledge, ask advice, and connect';
  String get communityAskQuestion =>
      isMalayalam ? 'ചോദ്യങ്ങൾ ചോദിക്കുക' : 'Ask a Question';
  String get communityQuestionHint => isMalayalam
      ? 'നിങ്ങളുടെ കാർഷിക സംശയങ്ങൾ ഇവിടെ എഴുതുക...'
      : 'Describe your farming question or observation...';
  String get communityComments => isMalayalam ? 'അഭിപ്രായങ്ങൾ' : 'Comments';
  String get communityAddComment =>
      isMalayalam ? 'അഭിപ്രായം രേഖപ്പെടുത്തുക...' : 'Write a comment...';
  String get communityNoPosts => isMalayalam
      ? 'പോസ്റ്റുകളൊന്നും കണ്ടെത്തിയില്ല. ആദ്യമായി ഒരു ചോദ്യം ചോദിക്കൂ!'
      : 'No community discussions found. Be the first to start a conversation!';
  String get communityOriginalPost =>
      isMalayalam ? 'യഥാർത്ഥ പോസ്റ്റ്' : 'Original Post';
  String get communityAuthorUnknown =>
      isMalayalam ? 'അജ്ഞാത കർഷകൻ' : 'Unknown User';

  // --- Weather & Alerts ---
  String get weatherTitle =>
      isMalayalam ? 'കാലാവസ്ഥ പ്രവചനം' : 'Weather Forecast';
  String get weatherModelDisclaimer => isMalayalam
      ? 'നിങ്ങളുടെ പ്രദേശത്തെ കാലാവസ്ഥയെക്കുറിച്ചുള്ള Open-Meteo പ്രവചനമാണിത്. കൃഷിയിടത്തിൽ വ്യത്യാസം വരാം.'
      : 'Open-Meteo estimates the weather near your farm. Conditions in your field may differ.';
  String get weatherTemp => isMalayalam ? 'താപനില' : 'Temperature';
  String get weatherHumidity => isMalayalam ? 'ഈർപ്പം' : 'Humidity';
  String get weatherWind => isMalayalam ? 'കാറ്റിന്റെ വേഗത' : 'Wind Speed';
  String get weatherPrecipitation =>
      isMalayalam ? 'മഴ സാധ്യത' : 'Precipitation';
  String get weatherCondition => isMalayalam ? 'സ്ഥിതി' : 'Condition';
  String get weatherUnavailable => isMalayalam
      ? 'കാലാവസ്ഥാ വിവരങ്ങൾ നിലവിൽ ലഭ്യമല്ല'
      : 'Weather data currently unavailable';
  String get alertsTitle =>
      isMalayalam ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ' : 'Weather Alerts';
  String get alertsNoActive => isMalayalam
      ? 'നിലവിൽ കാലാവസ്ഥാ മുന്നറിയിപ്പുകളൊന്നുമില്ല'
      : 'No active severe weather alerts for your district';

  // --- Crop Income Planner (renamed from Profit Maximizer) ---
  String get cropPlannerTitle =>
      isMalayalam ? 'വിള വരുമാന പ്ലാനർ' : 'Crop Income Planner';
  String get cropPlannerSubtitle => isMalayalam
      ? 'വിസ്തൃതിയും വിളവും അടിസ്ഥാനമാക്കിയുള്ള ചെലവ്-വരവ് കണക്കുകൂട്ടൽ'
      : 'Transparent cost-income calculation from identified inputs';
  String get cropPlannerAcreage =>
      isMalayalam ? 'കൃഷിഭൂമി (ഏക്കർ)' : 'Farmland (Acres)';
  String get cropPlannerAcreageHint =>
      isMalayalam ? 'ഏക്കർ രേഖപ്പെടുത്തുക' : 'Enter acres';
  String get cropPlannerExpectedYield => isMalayalam
      ? 'പ്രതീക്ഷിക്കുന്ന വിളവ് (ക്വിന്റൽ)'
      : 'Expected Yield (Quintals)';
  String get cropPlannerEstimatedIncome =>
      isMalayalam ? 'പ്രതീക്ഷിത വരുമാനം' : 'Estimated Gross Income';
  String get cropPlannerEstimatedCost =>
      isMalayalam ? 'പ്രതീക്ഷിത ചെലവ്' : 'Estimated Total Cost';
  String get cropPlannerNetMargin =>
      isMalayalam ? 'പ്രതീക്ഷിത അറ്റാദായം' : 'Estimated Net Margin';
  String get cropPlannerInputsRequired => isMalayalam
      ? 'കണക്കുകൂട്ടാൻ ഭൂമിയുടെ വിസ്തൃതിയും കൃഷി വിവരങ്ങളും നൽകുക.'
      : 'Farmer-entered acreage and crop information required.';
  String get cropPlannerFormulaExplanation => isMalayalam
      ? 'സൂത്രവാക്യം: വരുമാനം = വിളവ് × വിപണി വില; അറ്റാദായം = വരുമാനം - കൃഷി ചെലവ്.'
      : 'Formula: Gross = Yield × Mandi Price; Net = Gross - Production Cost.';

  // --- Voice Controls & States ---
  String get voiceInteractionTitle =>
      isMalayalam ? 'ശബ്ദ സഹായി' : 'Voice Assistant';
  String get voiceStateIdle =>
      isMalayalam ? 'സംസാരിക്കാൻ അമർത്തുക' : 'Push to talk';
  String get voiceStateListening => isMalayalam
      ? 'കേൾക്കുന്നു... കമാൻഡ് പറയൂ'
      : 'Listening... speak a command';
  String get voiceStateProcessing =>
      isMalayalam ? 'പരിശോധിക്കുന്നു...' : 'Processing command...';
  String get voiceStateSpeaking =>
      isMalayalam ? 'മറുപടി നൽകുന്നു...' : 'Speaking reply...';
  String get voiceStateClarifying => isMalayalam
      ? 'വ്യക്തത ആവശ്യമാണ്... വീണ്ടും പറയൂ'
      : 'Awaiting clarification... please repeat';
  String get voiceStateFailed => isMalayalam
      ? 'കമാൻഡ് മനസ്സിലായില്ല. വീണ്ടും ശ്രമിക്കൂ.'
      : 'Command not recognized. Please try again.';
  String get voiceMicPermissionTitle =>
      isMalayalam ? 'മൈക്രോഫോൺ അനുമതി' : 'Microphone Permission';
  String get voiceMicPermissionBody => isMalayalam
      ? 'ശബ്ദത്തിലൂടെ നാവിഗേറ്റ് ചെയ്യാൻ മൈക്രോഫോൺ അനുമതി ആവശ്യമാണ്.'
      : 'Microphone permission is required for voice navigation.';
  String get voiceMicPermissionGrant =>
      isMalayalam ? 'അനുമതി നൽകുക' : 'Grant Permission';
  String get voiceActionStop => isMalayalam ? 'നിർത്തുക' : 'Stop Speaking';
  String get voiceActionRepeat => isMalayalam ? 'വീണ്ടും പറയുക' : 'Repeat';
  String get voiceActionChangeLanguage =>
      isMalayalam ? 'ഭാഷ മാറ്റുക' : 'Change Language';
  String get voiceCommandUnderstood =>
      isMalayalam ? 'തുറക്കുന്നു...' : 'Opening...';

  // --- First-Run Language Selection & Location Prompt ---
  String get langPromptTitle =>
      isMalayalam ? 'ഭാഷ തിരഞ്ഞെടുക്കുക' : 'Choose Your Language';
  String get langPromptLocationRationale => isMalayalam
      ? 'നിങ്ങളുടെ കൃഷിസ്ഥലത്തിന് അനുയോജ്യമായ വിപണി നിരക്കുകളും പ്രാദേശിക ഭാഷയും നിർദ്ദേശിക്കാൻ ലൊക്കേഷൻ അനുമതി ചോദിക്കുന്നു.'
      : 'We request location to suggest regional market prices, weather advisories, and language preferences.';
  String get langPromptSuggestionHeader =>
      isMalayalam ? 'മലയാളത്തിലേക്ക് മാറ്റണോ?' : 'Switch to Malayalam?';
  String get langPromptSuggestionBody => isMalayalam
      ? 'നിങ്ങൾ കേരളത്തിലാണെന്ന് കാണുന്നു. അഗ്രി-കീ മലയാളത്തിൽ ഉപയോഗിക്കാൻ താല്പര്യമുണ്ടോ?'
      : 'We noticed your farm location is in Kerala. Would you like to use Agry-Key in Malayalam?';
  String get langPromptSwitchMalayalam =>
      isMalayalam ? 'അതെ, മലയാളം' : 'Switch to Malayalam';
  String get langPromptKeepEnglish =>
      isMalayalam ? 'ഇംഗ്ലീഷിൽ തുടരുക' : 'Keep English';
  String get langPromptChooseOther =>
      isMalayalam ? 'മറ്റൊരു ഭാഷ' : 'Choose another language';
  String get langExplicitChoiceSaved => isMalayalam
      ? 'ഭാഷ മലയാളമായി തിരഞ്ഞെടുത്തു'
      : 'English language preference saved';

  // --- Filter & Alerts Section ---
  String get filterAll => isMalayalam ? 'എല്ലാം' : 'All';
  String get filterWeather => isMalayalam ? 'കാലാവസ്ഥ' : 'Weather';
  String get filterOrders => isMalayalam ? 'ഓർഡറുകൾ' : 'Orders';
  String get actionSyncWeather => isMalayalam
      ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ പുതുക്കുക'
      : 'Sync Weather Alerts';
  String get alertsWeatherSynced => isMalayalam
      ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ വിജയകരമായി പുതുക്കി'
      : 'Weather alerts synchronized';
  String get alertsLoading => isMalayalam
      ? 'അറിയിപ്പുകൾ പരിശോധിക്കുന്നു...'
      : 'Loading farmer alerts...';

  // --- Settings Screen ---
  String get settingsLanguageTitle => isMalayalam ? 'ഭാഷ' : 'Language';
  String get settingsNotificationsTitle =>
      isMalayalam ? 'അറിയിപ്പുകൾ' : 'Notifications';
  String get settingsNotificationsSubtitle => isMalayalam
      ? 'അറിയിപ്പ് ക്രമീകരണങ്ങൾ മാറ്റുക'
      : 'Manage notification settings';
  String get settingsPrivacyTitle =>
      isMalayalam ? 'സ്വകാര്യതയും സുരക്ഷയും' : 'Privacy & Security';
  String get settingsPrivacySubtitle =>
      isMalayalam ? 'സ്വകാര്യതാ ക്രമീകരണങ്ങൾ' : 'Manage privacy settings';
  String get settingsHelpTitle =>
      isMalayalam ? 'സഹായവും പിന്തുണയും' : 'Help & Support';
  String get settingsHelpSubtitle =>
      isMalayalam ? 'സഹായത്തിനായി ബന്ധപ്പെടുക' : 'Contact support';
  String get settingsAppUpdateTitle =>
      isMalayalam ? 'ആപ്പ് അപ്ഡേറ്റ്' : 'App Update';
  String get settingsAppUpdateCheck => isMalayalam ? 'പരിശോധിക്കുക' : 'Check';
  String get settingsAppVersionPrefix =>
      isMalayalam ? 'നിലവിലെ പതിപ്പ്:' : 'Current Version:';
  String get settingsAboutTitle =>
      isMalayalam ? 'അഗ്രി-കീയെക്കുറിച്ച്' : 'About AGRI KEY';
  String get settingsAboutSubtitle => isMalayalam
      ? 'സ്മാർട്ട് കാർഷിക സഹായി'
      : 'Autonomous Agricultural Intelligence Companion';
  String get settingsReviewed => isMalayalam ? '(പരിശോധിച്ചത്)' : '(Reviewed)';
  String get settingsUnreviewed =>
      isMalayalam ? '(പരിശോധിക്കാത്ത പരിഭാഷ)' : '(Unreviewed translation)';

  // --- Crop Planner & Advisory ---
  String get plannerDistrictSelectError => isMalayalam
      ? 'കൃത്യമായ വിള നിർദ്ദേശങ്ങൾ ലഭിക്കുന്നതിന് ദയവായി നിങ്ങളുടെ ജില്ല തിരഞ്ഞെടുക്കുക.'
      : 'Please select your district to get tailored crop advisory.';
  String get plannerVoiceUnavailable => isMalayalam
      ? 'വിള വരുമാന പ്ലാനർ വിവരങ്ങൾ നിലവിൽ ലഭ്യമല്ല. തത്സമയ വിവരങ്ങൾ അല്ലെങ്കിൽ കർഷക വിവരങ്ങൾ ആവശ്യമാണ്.'
      : 'Crop income planner data is currently unavailable. Live observations or farmer input required.';
  String get plannerPlotHeader =>
      isMalayalam ? 'അഗ്രിസ്റ്റാക്ക് കൃഷിഭൂമി വിവരങ്ങൾ' : 'Farmer Land Parcel';
  String get plannerNoPlotRecord => isMalayalam
      ? 'രജിസ്റ്റർ ചെയ്ത പ്ലോട്ട് ലഭ്യമല്ല'
      : 'No registered plot record';
  String get plannerLiveGps => isMalayalam ? 'തത്സമയം' : 'LIVE GPS SYNC';
  String get plannerPriceForecastActive =>
      isMalayalam ? 'വിപണി വില പ്രവചനം' : 'Market Price Forecast Active';
  String get plannerCultivationArea => isMalayalam
      ? 'കൃഷിഭൂമി വിസ്തീർണം (കർഷകൻ നൽകിയത്):'
      : 'Cultivation Area (Farmer Entered):';
  String get plannerAcres => isMalayalam ? 'ഏക്കർ' : 'Acres';
  String get plannerSelectSoilType =>
      isMalayalam ? 'മണ്ണ് തിരഞ്ഞെടുക്കുക:' : 'Select Soil Type:';
  String get plannerWaterSource =>
      isMalayalam ? 'ജലസ്രോതസ്സ്:' : 'Water & Irrigation Source:';
  String get plannerDays => isMalayalam ? 'ദിവസം' : 'Days';
  String get plannerStop => isMalayalam ? 'നിർത്തൂ' : 'Stop';
  String get plannerListen => isMalayalam ? 'കേൾക്കൂ' : 'Listen';
  String get plannerProjectedNetProfit =>
      isMalayalam ? 'പ്രതീക്ഷിക്കുന്ന അറ്റാദായം' : 'PROJECTED NET PROFIT';
  String get plannerMetricExpectedYield =>
      isMalayalam ? 'പ്രതീക്ഷിക്കുന്ന വിളവ്:' : 'Expected Yield:';
  String get plannerMetricHarvestPrice => isMalayalam
      ? 'വിളവെടുപ്പ് വിപണി വില:'
      : 'Forecasted Mandi Price at Harvest:';
  String get plannerMetricGrossRevenue =>
      isMalayalam ? 'മൊത്തം വരുമാനം:' : 'Gross Harvest Revenue:';
  String get plannerMetricSeedCost =>
      isMalayalam ? 'വിത്ത് ചെലവ്:' : 'Seed & Nursery Cost:';
  String get plannerMetricFertilizerCost =>
      isMalayalam ? 'വളം ചെലവ്:' : 'Fertilizer Cost:';
  String get plannerMetricLaborCost =>
      isMalayalam ? 'കൂലി, ജലസേചനം:' : 'Labor & Irrigation:';
  String get plannerMetricTransportCost =>
      isMalayalam ? 'മണ്ടി ചരക്കുകൂലി:' : 'APMC Mandi Transport Logistics:';
  String get plannerMetricTotalInvestment =>
      isMalayalam ? 'ആകെ മുടക്കുമുതൽ:' : 'Total Required Investment:';
  String get plannerMetricRoi => isMalayalam ? 'ലാഭശതമാനം' : 'ROI';
  String get plannerScenarioDisclaimer => isMalayalam
      ? 'കണക്കുകൂട്ടൽ കർഷകൻ നൽകിയ വിവരങ്ങളും വിപണി നിരക്കുകളും അടിസ്ഥാനമാക്കി (സാധ്യത മാത്രം, ഉറപ്പല്ല).'
      : 'Scenario, not a guarantee (calculations based strictly on farmer inputs and market rates)';
  String get plannerUnavailableTitle => isMalayalam
      ? 'വിള വരുമാന വിവരങ്ങൾ ലഭ്യമല്ല'
      : 'Crop Income Optimization Unavailable';
  String get plannerUnavailableReasonDefault => isMalayalam
      ? 'ഈ പ്ലോട്ടിനുള്ള വിത്ത്, വളം, ഉത്പാദന ചെലവുകൾ ലഭ്യമല്ല. തത്സമയ വിവരങ്ങൾ അല്ലെങ്കിൽ കർഷക വിവരങ്ങൾ ആവശ്യമാണ്.'
      : 'Crop financial benchmarks (yield, input costs, mandi prices) are not available for this plot. Live observation or farmer input required.';
  String get plannerRankedAlternativesTitle => isMalayalam
      ? 'കൂടുതൽ ലാഭം തരുന്ന ഇതര വിളകൾ'
      : 'Ranked Crop Alternatives for Maximum Return';
  String get plannerRankedAlternativesSubtitle => isMalayalam
      ? 'രേഖപ്പെടുത്തിയ പ്ലോട്ടും വിപണി വിലകളും അടിസ്ഥാനമാക്കി കണക്കാക്കിയത്.'
      : 'Calculated from farmer-entered acreage, soil type, and market prices.';
  String get plannerVoiceHint => isMalayalam
      ? 'വിളകളെക്കുറിച്ച് ചോദിക്കാൻ മൈക്ക് അമർത്തുക'
      : 'Tap mic to ask questions about these crops';
  String get plannerLoadingMessage => isMalayalam
      ? 'വിള വരുമാന കണക്കുകൾ തയ്യാറാക്കുന്നു...'
      : 'Calculating crop income estimates from acreage, soil type, and mandi prices...';

  // --- Dashboard ---
  String get dashboardGreetingMorning =>
      isMalayalam ? 'സുപ്രഭാതം' : 'Good Morning';
  String get dashboardGreetingAfternoon =>
      isMalayalam ? 'ശുഭദിനം' : 'Good Afternoon';
  String get dashboardGreetingEvening =>
      isMalayalam ? 'ശുഭസായാഹ്നം' : 'Good Evening';
  String dashboardVoiceGreeting(String location, String temp) => isMalayalam
      ? 'നമസ്കാരം! $location ൽ ഇന്നത്തെ കാലാവസ്ഥ $temp ആണ്. നിങ്ങളുടെ മണ്ണിന് അനുയോജ്യമായ വിള നിർദ്ദേശങ്ങൾ പരിശോധിക്കൂ.'
      : 'Welcome to AgriKey. Current temperature in $location is $temp. Tap Crop Advisory to hear the best crops for your farm.';
  String get dashboardWeatherHumidity => isMalayalam ? 'ആർദ്രത' : 'Humidity';
  String get dashboardTapForDetails =>
      isMalayalam ? 'കൂടുതൽ വിവരങ്ങൾ' : 'Tap for details';
  String get dashboardLocationNotSet =>
      isMalayalam ? 'സ്ഥലം നൽകിയിട്ടില്ല' : 'Location Not Set';
  String get dashboardOccupationNotSet =>
      isMalayalam ? 'തൊഴിൽ നൽകിയിട്ടില്ല' : 'Occupation Not Set';
  String get dashboardSelectDistrictLocation =>
      isMalayalam ? 'ജില്ല തിരഞ്ഞെടുക്കുക' : 'Select District Location';
  String get dashboardSelectDistrictPrompt => isMalayalam
      ? 'കാലാവസ്ഥയും നിർദ്ദേശങ്ങളും ലഭിക്കാൻ ജില്ല തിരഞ്ഞെടുക്കുക.'
      : 'Tap to select your district for weather and advisory.';
  String get dashboardWeatherUnavailable =>
      isMalayalam ? 'കാലാവസ്ഥ ലഭ്യമല്ല' : 'Weather Unavailable';
  String get dashboardWeatherRetry => isMalayalam
      ? 'വിവരങ്ങൾ ലഭ്യമായില്ല. വീണ്ടും ശ്രമിക്കാൻ അമർത്തുക.'
      : 'Live data could not be retrieved. Tap to retry.';
  String get dashboardTodaysWeather =>
      isMalayalam ? 'ഇന്നത്തെ കാലാവസ്ഥ' : "Today's Weather";
  String get dashboardFarmerAlerts =>
      isMalayalam ? 'കർഷക അറിയിപ്പുകൾ' : 'Farmer Alerts';
  String get dashboardAlertsSubtitle => isMalayalam
      ? 'കാലാവസ്ഥ, പദ്ധതികൾ, കൃഷി വിവരങ്ങൾ'
      : 'Weather, Schemes & Farm Updates';
  String get dashboardAskAgriKey =>
      isMalayalam ? 'AGRI KEYനോട് ചോദിക്കൂ' : 'Ask AGRI KEY';
  String get dashboardAskAgriKeySub => isMalayalam
      ? 'കാലാവസ്ഥ • മാർക്കറ്റ് • വിളകൾ • AI ഉപദേശം'
      : 'Weather • Market • Crops • AI Advice';
  String get dashboardStartSpeaking =>
      isMalayalam ? 'സംസാരം ആരംഭിക്കുക' : 'Start Speaking';
  String get dashboardCropIncomePlannerTitle =>
      isMalayalam ? 'വിള വരുമാന പ്ലാനർ' : 'Crop Income Planner';
  String get dashboardNewBadge => isMalayalam ? 'പുതിയത്' : 'NEW';
  String get dashboardCropIncomePlannerSub => isMalayalam
      ? 'വളം, മണ്ടി ചരക്കുകൂലി, കാലാവസ്ഥ എന്നിവ കണക്കാക്കി ലാഭം കണ്ടെത്തൂ.'
      : 'Calculates net profit after fertilizer, mandi transport & weather risks.';
  String get dashboardQuickActions =>
      isMalayalam ? 'ദ്രുത സേവനങ്ങൾ' : 'Quick Actions';
  String get dashboardActionProducts =>
      isMalayalam ? 'ഉൽപ്പന്നങ്ങൾ' : 'Products';
  String get dashboardActionWeather => isMalayalam ? 'കാലാവസ്ഥ' : 'Weather';
  String get dashboardActionMarket => isMalayalam ? 'മാർക്കറ്റ്' : 'Market';
  String get dashboardActionSoil => isMalayalam ? 'മണ്ണ്' : 'Soil';
  String get dashboardActionCrop => isMalayalam ? 'വിള' : 'Crop';
  String get dashboardActionAntiFraud =>
      isMalayalam ? 'വ്യാജവിരുദ്ധം' : 'Anti-Fraud';
  String get dashboardActionSchemes => isMalayalam ? 'പദ്ധതികൾ' : 'Schemes';
  String get dashboardActionCommunity => isMalayalam ? 'സമൂഹം' : 'Community';
  String get dashboardActionOrders => isMalayalam ? 'ഓർഡറുകൾ' : 'Orders';
  String get dashboardActionAIAssistant =>
      isMalayalam ? 'AI സഹായി' : 'AI Assistant';
  String get dashboardViewAllServices =>
      isMalayalam ? 'എല്ലാ സേവനങ്ങളും കാണുക' : 'View All Services';
  String get dashboardAiRecommendation =>
      isMalayalam ? 'AI ശുപാർശ' : 'AI Recommendation';
  String get dashboardAiRecommendationBody => isMalayalam
      ? 'ഇന്നത്തെ കാലാവസ്ഥ പ്രവചനപ്രകാരം ജലസേചനം വൈകുന്നേരത്തേക്ക് മാറ്റാം.'
      : "Based on today's weather forecast, irrigation can be postponed until evening.";
  String get dashboardNearbyVetServices =>
      isMalayalam ? 'അടുത്തുള്ള മൃഗാശുപത്രികൾ' : 'Nearby Veterinary Services';
  String get dashboardEmergencyVetSupport => isMalayalam
      ? 'അടിയന്തിര വെറ്ററിനറി സഹായം'
      : 'Emergency Veterinary Support';
  String get dashboardVetPolyclinic => isMalayalam
      ? 'ജില്ലാ വെറ്ററിനറി പോളിക്ലിനിക്ക്'
      : 'District Veterinary Polyclinic';
  String get dashboardVetHospitalSub => isMalayalam
      ? 'സർക്കാർ ആശുപത്രി, എമർജൻസി & മൊബൈൽ ആംബുലൻസ് യൂണിറ്റ്'
      : 'Government Hospital, Emergency & Mobile Ambulance Unit';
  String get dashboardCallingVetHelpline => isMalayalam
      ? 'വെറ്ററിനറി ഹെൽപ്പ് ലൈനിലേക്ക് വിളിക്കുന്നു: +91 9447012345 / 1962'
      : 'Calling Veterinary Helpline: +91 9447012345 / 1962';
  String get dashboardCall1962 =>
      isMalayalam ? '1962 ലേക്ക് വിളിക്കുക' : 'Call 1962';
  String get dashboardNavHome => isMalayalam ? 'ഹോം' : 'Home';
  String get dashboardNavMarket => isMalayalam ? 'മാർക്കറ്റ്' : 'Market';
  String get dashboardNavSchemes => isMalayalam ? 'പദ്ധതികൾ' : 'Schemes';
  String get dashboardNavCommunity => isMalayalam ? 'സമൂഹം' : 'Community';
  String get dashboardNavProfile => isMalayalam ? 'പ്രൊഫൈൽ' : 'Profile';
  String get dashboardDailyTipsTitle => isMalayalam
      ? 'ഇന്നത്തെ കാർഷിക നിർദ്ദേശങ്ങൾ'
      : 'Daily Agricultural Advisory';
  String get dashboardQuickServicesTitle =>
      isMalayalam ? 'പ്രധാന സേവനങ്ങൾ' : 'Core Services';
  String get dashboardCropIncomePlannerDesc =>
      isMalayalam ? 'വിള വരുമാന പ്ലാനർ' : 'Crop Income Planner';
  String get dashboardMarketPricesDesc =>
      isMalayalam ? 'തത്സമയ വിപണി വിലകൾ' : 'Live Mandi Prices';
  String get dashboardSchemesDesc =>
      isMalayalam ? 'സർക്കാർ ധനസഹായങ്ങൾ' : 'Government Welfare Schemes';
  String get dashboardCommunityDesc =>
      isMalayalam ? 'കർഷക കൂട്ടായ്മ' : 'Farmer Community Network';
  String get dashboardSoilHealthDesc =>
      isMalayalam ? 'മണ്ണ് പരിശോധനാ ഫലം' : 'Soil Health & Testing';
  String get dashboardWeatherAdvisoryDesc =>
      isMalayalam ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ' : 'Weather Alerts & Forecast';
  String get dashboardVoiceCompanionHint => isMalayalam
      ? 'ചോദ്യങ്ങൾ ചോദിക്കാൻ മൈക്ക് അമർത്തുക'
      : 'Tap mic to ask questions or navigate';
  String get dashboardRecentActivity =>
      isMalayalam ? 'സമീപകാല വിവരങ്ങൾ' : 'Recent Updates';
  String get dashboardMarketTrends =>
      isMalayalam ? 'വിപണി മാറ്റങ്ങൾ' : 'Market Price Highlights';
}

class _AppLocalizationsDelegate
    extends LocalizationsDelegate<AppLocalizations> {
  const _AppLocalizationsDelegate();

  @override
  bool isSupported(Locale locale) => AppLocalizations.supportedLocales
      .any((supported) => supported.languageCode == locale.languageCode);

  @override
  Future<AppLocalizations> load(Locale locale) {
    return SynchronousFuture<AppLocalizations>(AppLocalizations(locale));
  }

  @override
  bool shouldReload(_AppLocalizationsDelegate old) => false;
}

extension AppLocalizationsContext on BuildContext {
  AppLocalizations get l10n => AppLocalizations.of(this);
}
