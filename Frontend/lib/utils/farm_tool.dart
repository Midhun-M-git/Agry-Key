import 'package:flutter/material.dart';
import 'localization.dart';

enum FarmTool {
  map(Icons.map_outlined, "Farm map", "കൃഷിയിടം", "खेत का नक्शा",
      "பண்ணை வரைபடம்", [
    "my field",
    "where is my field",
    "where’s my field",
    "where's my field",
    "measure my field",
    "measure my land",
    "field map",
    "എന്റെ കൃഷിയിടം",
    "സ്ഥലം അളക്കണം",
    "മാപ്പ്",
    "കൃഷിയിടത്തിന്റെ മാപ്പ്"
  ]),
  crops(Icons.grass_rounded, "My crops", "വിളകൾ", "फसल सलाह", "பயிர் ஆலோசனை", [
    "crops",
    "crop advice",
    "crop advisory",
    "വിള",
    "വിള ഉപദേശം",
    "എന്റെ വിളകൾ"
  ]),
  soil(Icons.compost_rounded, "Soil", "മണ്ണ്", "मिट्टी", "மண்", [
    "soil health",
    "soil report",
    "soil details",
    "മണ്ണിന്റെ വിവരം",
    "മണ്ണിന്റെ റിപ്പോർട്ട്"
  ]),
  weather(Icons.wb_sunny_outlined, "Weather", "കാലാവസ്ഥ", "मौसम", "வானிலை",
      ["forecast", "weather forecast", "കാലാവസ്ഥ പ്രവചനം"]),
  calendar(
      Icons.event_note_outlined,
      "Calendar",
      "കലണ്ടർ",
      "कैलेंडर",
      "நாட்காட்டி",
      ["crop calendar", "farm calendar", "വിള കലണ്ടർ", "കൃഷി കലണ്ടർ"]),
  equipment(Icons.agriculture_outlined, "Equipment", "ഉപകരണങ്ങൾ", "उपकरण",
      "உபகரணங்கள்", [
    "tools",
    "farm tools",
    "machinery",
    "tractor",
    "ട്രാക്ടർ",
    "യന്ത്രങ്ങൾ"
  ]),
  profit(
      Icons.savings_outlined, "Profit planner", "ലാഭക്കണക്ക്", "लाभ", "லாபம்", [
    "calculate profit",
    "profit calculator",
    "ലാഭം കണക്കാക്കുക",
    "ലാഭം നോക്കണം"
  ]),
  prices(Icons.trending_up_rounded, "Prices", "വിലകൾ", "बाज़ार मूल्य",
      "சந்தை விலைகள்", [
    "market prices",
    "market rates",
    "വിപണി വില",
    "മാർക്കറ്റ് വിലകൾ",
    "വിലവിവരം"
  ]),
  products(
      Icons.inventory_2_outlined,
      "My products",
      "ഉൽപ്പന്നങ്ങൾ",
      "उत्पाद",
      "பொருட்கள்",
      ["products", "my produce", "എന്റെ ഉൽപ്പന്നങ്ങൾ", "എന്റെ ഉല്പന്നങ്ങൾ"]),
  orders(Icons.receipt_long_outlined, "My orders", "ഓർഡറുകൾ", "ऑर्डर",
      "ஆர்டர்கள்", [
    "orders",
    "order history",
    "where are my orders",
    "എന്റെ ഓർഡറുകൾ",
    "ഓർഡർ",
    "ഓർഡറുകൾ നോക്കണം"
  ]),
  buyers(Icons.handshake_outlined, "Buyers", "വാങ്ങുന്നവർ", "खरीदार",
      "வாங்குபவர்", [
    "find buyers",
    "find a buyer",
    "buyer",
    "buyers near me",
    "വാങ്ങാൻ ആളെ കണ്ടെത്തണം"
  ]),
  market(Icons.storefront_outlined, "Marketplace", "ചന്ത", "मार्केटप्लेस",
      "சந்தை", ["marketplace", "shop", "മാർക്കറ്റ് പ്ലേസ്"]),
  verify(Icons.verified_user_outlined, "Verify MRP", "MRP പരിശോധന",
      "धोखाधड़ी रोधी MRP", "மோசடி தடுப்பு MRP", [
    "വില പരിശോധിക്കുക",
    "check mrp",
    "verify product",
    "anti-fraud mrp",
    "വ്യാജവിരുദ്ധ mrp"
  ]),
  schemes(
      Icons.account_balance_outlined,
      "Schemes",
      "പദ്ധതികൾ",
      "योजनाएँ",
      "திட்டங்கள்",
      ["government schemes", "subsidies", "സർക്കാർ പദ്ധതികൾ", "സബ്സിഡി"]),
  community(Icons.groups_outlined, "Community", "കർഷക കൂട്ടായ്മ", "समुदाय",
      "சமூகம்", ["farmer community", "സമൂഹം"]),
  experts(
      Icons.support_agent_rounded,
      "Experts",
      "വിദഗ്ധർ",
      "विशेषज्ञ",
      "நிபுணர்கள்",
      ["talk to an expert", "find an expert", "expert help", "വിദഗ്ധരെ കാണണം"]),
  alerts(Icons.notifications_none_rounded, "Alerts", "അറിയിപ്പുകൾ", "अपडेट्स",
      "புதுப்பிப்புகள்", ["updates", "notifications", "അപ്ഡേറ്റുകൾ"]),
  profile(Icons.person_outline_rounded, "My profile", "പ്രൊഫൈൽ", "प्रोफ़ाइल",
      "சுயவிவரம்", ["profile", "my account", "എന്റെ പ്രൊഫൈൽ"]),
  chat(Icons.forum_outlined, "Chat", "ചാറ്റ്", "AI विशेषज्ञ", "AI நிபுணர்",
      ["text chat", "ai chat", "ചാറ്റ് കാണണം"]),
  harvest(Icons.scale_outlined, "Record harvest", "വിളവ് ചേർക്കുക",
      "उपज दर्ज करें", "அறுவடை பதிவு", [
    "record my harvest",
    "record yield",
    "add harvest",
    "വിളവ് രേഖപ്പെടുത്തുക",
    "വിളവെടുപ്പ് രേഖപ്പെടുത്തണം"
  ]),
  services(
      Icons.grid_view_rounded,
      "All services",
      "സേവനങ്ങൾ",
      "सभी सेवाएँ",
      "அனைத்து சேவைகள்",
      ["services", "all tools", "എല്ലാ സേവനങ്ങളും", "എല്ലാ സേവനങ്ങളും കാണുക"]);

  final IconData icon;
  final String en, ml, hi, ta;
  final List<String> aliases;
  const FarmTool(this.icon, this.en, this.ml, this.hi, this.ta, this.aliases);
  String get label => L10n.get(en, ml, hi, ta);
  // Only whole destination phrases trigger navigation. Preserve questions
  // containing the same words for the conversation.
  static FarmTool? requested(String text) {
    final q = text
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'[.!?,]+$'), '')
        .replaceAll(RegExp(r'\s+'), ' ')
        .replaceFirst(
            RegExp(
                r'^(?:(?:can you |could you )?(?:please )?(?:open |take me to |go to |show me |show |i want to see |check )|തുറക്കൂ |കാണിക്കൂ )'),
            '')
        .replaceFirst(RegExp(r'^(?:the |എന്റെ )'), '')
        .replaceFirst(
            RegExp(
                r' (?:please|കാണിക്കൂ|കാണിക്കാമോ|തുറക്കൂ|തുറക്കുക|നോക്കാം|കാണണം|കാണിച്ചു തരൂ)$'),
            '');
    for (final tool in values) {
      if ([
        tool.en.toLowerCase(),
        tool.ml.toLowerCase(),
        tool.hi,
        tool.ta,
        ...tool.aliases
      ].contains(q)) {
        return tool;
      }
    }
    return null;
  }
}
