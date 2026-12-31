import '../services/farm_reference.dart';

String marketCropQuery(String words) {
  final query = words.trim().replaceFirst(RegExp(r'[?.!]+$'), '').trim();
  const names = {
    'നെല്ല്': 'Paddy',
    'നെല്ലിന്റെ': 'Paddy',
    'നെല്ലിന്': 'Paddy',
    'തക്കാളി': 'Tomato',
    'തക്കാളിയുടെ': 'Tomato',
    'തക്കാളിക്ക്': 'Tomato',
    'വാഴപ്പഴം': 'Banana',
    'വാഴ': 'Banana',
    'നിലക്കടല': 'Groundnut',
    'നിലക്കടലയുടെ': 'Groundnut',
    'നിലക്കടലയ്ക്ക്': 'Groundnut',
    'തേങ്ങ': 'Coconut',
    'തേങ്ങയുടെ': 'Coconut',
    'ഇഞ്ചി': 'Ginger',
    'കുരുമുളക്': 'Black Pepper',
    'മഞ്ഞൾ': 'Turmeric',
    'മരച്ചീനി': 'Tapioca',
    'കപ്പ': 'Tapioca',
    'വെണ്ടയ്ക്ക': 'Bhindi',
    'വെണ്ടക്ക': 'Bhindi',
    'വെണ്ട': 'Bhindi',
    'भिंडी': 'Bhindi',
    'വെള്ളരിക്ക': 'Cucumber',
    'खीरा': 'Cucumber',
    'വഴുതന': 'Brinjal',
    'बैंगन': 'Brinjal',
    'പച്ചമുളക്': 'Green Chilli',
    'ബീൻസ്': 'French Beans',
  };
  final crop = query
      .replaceFirst(RegExp(r'^(ഇന്ന്|ഇന്നത്തെ) +'), '')
      .replaceFirst(
          RegExp(r' +(ഇന്ന് |ഇന്നത്തെ )?(വില|എന്ത് വില)( എത്ര| എത്രയാണ്)?$'),
          '');
  if (names.containsKey(crop)) return names[crop]!;
  final plain = crop
      .replaceFirst(
          RegExp(
              r"^(?:(?:please |can you |could you )?(?:tell me |show me )?)?(?:what(?: is|['’]s) |how much (?:is |for )?)?(?:the )?(?:today['’]s |today |innu |innathe |आज का |आज |இன்று )?(?:market )?(?:(?:price|rate)(?: of| for)? )?",
              caseSensitive: false),
          '')
      .replaceFirst(
          RegExp(
              r" (?:today['’]s )?(?:(?:market )?(?:price|rate)(?: today)?|today|vila(?: ethra)?|(?:का |की )?(?:भाव|दाम|कीमत)(?: क्या है| कितना है)?|விலை(?: என்ன)?|ధర|ಬೆಲೆ|দাম)$",
              caseSensitive: false),
          '')
      .trim();
  const aliases = {
    'വാഴപ്പഴത്തിന്റെ': 'Banana',
    'പഴം': 'Banana',
    'vazha': 'Banana',
    'pazham': 'Banana',
    'vazhappazham': 'Banana',
    'केला': 'Banana',
    'केले': 'Banana',
    'வாழைப்பழம்': 'Banana',
    'అరటి': 'Banana',
    'ಬಾಳೆಹಣ್ಣು': 'Banana',
    'কলা': 'Banana',
    'ടൊമാറ്റോ': 'Tomato',
    'thakkali': 'Tomato',
    'takali': 'Tomato',
    'टमाटर': 'Tomato',
    'தக்காளி': 'Tomato',
    'టమాటా': 'Tomato',
    'ಟೊಮೇಟೊ': 'Tomato',
    'টমেটো': 'Tomato',
    'നാളികേരം': 'Coconut',
    'thenga': 'Coconut',
    'नारियल': 'Coconut',
    'தேங்காய்': 'Coconut',
    'സവാള': 'Onion',
    'പച്ച ഉള്ളി': 'Onion',
    'प्याज': 'Onion',
    'வெங்காயம்': 'Onion',
    'ఉల్లిపాయ': 'Onion',
    'ಈರುಳ್ಳಿ': 'Onion',
    'পেঁয়াজ': 'Onion',
    'ഉരുളക്കിഴങ്ങ്': 'Potato',
    'आलू': 'Potato',
    'உருளைக்கிழங்கு': 'Potato',
    'আলু': 'Potato',
    'ഗോതമ്പ്': 'Wheat',
    'गेहूँ': 'Wheat',
    'गेहूं': 'Wheat',
    'கோதுமை': 'Wheat',
    'മക്കച്ചോളം': 'Maize',
    'मक्का': 'Maize',
    'മുളക്': 'Chilli',
    'മാങ്ങ': 'Mango',
    'आम': 'Mango',
  };
  if (names.containsKey(plain)) return names[plain]!;
  final mapped = aliases[plain.toLowerCase()];
  if (mapped != null) return mapped;
  return switch (SupportPrice.key(plain)) {
    'paddy' when !plain.toLowerCase().contains('common') => 'Paddy',
    'groundnut' => 'Groundnut',
    _ => plain.isEmpty ? query : plain,
  };
}
