import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

void main() => runApp(const TutorApp());
class TutorApp extends StatelessWidget {
  const TutorApp({super.key, this.autoLoad = true});
  final bool autoLoad;
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Ithute School',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(useMaterial3: true, colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff126b68)), scaffoldBackgroundColor: const Color(0xfff3f7f6)),
    home: ResearchPage(autoLoad: autoLoad),
  );
}
class ResearchPage extends StatefulWidget {
  const ResearchPage({super.key, this.autoLoad = true});
  final bool autoLoad;
  @override
  State<ResearchPage> createState() => _ResearchPageState();
}
class _ResearchPageState extends State<ResearchPage> {
  final form = GlobalKey<FormState>();
  final town = TextEditingController();
  final answers = <String, String>{};
  final courses = <String>{};
  Map<String, dynamic>? options;
  Map<String, dynamic>? summary;
  bool consent = false, busy = false, admin = false;
  String? error, reference;
  Uri endpoint(String path) => Uri.base.resolve('/api/market-research/$path');
  @override
  void initState() { super.initState(); if (widget.autoLoad) load(); }
  @override
  void dispose() { town.dispose(); super.dispose(); }
  Future<void> load() async {
    try {
      final response = await http.get(endpoint('options')).timeout(const Duration(seconds: 15));
      if (response.statusCode != 200) throw Exception();
      if (mounted) setState(() { options = jsonDecode(response.body); error = null; });
    } catch (_) { if (mounted) setState(() => error = 'Unable to load the survey. Please try again.'); }
  }
  Future<void> submit() async {
    if (!form.currentState!.validate() || !consent || courses.isEmpty) {
      setState(() => error = 'Please complete all questions, select a course and accept the consent statement.');
      return;
    }
    setState(() { busy = true; error = null; });
    try {
      final response = await http.post(endpoint('responses'), headers: {'Content-Type': 'application/json'}, body: jsonEncode({...answers, 'town': town.text.trim(), 'courses': courses.toList(), 'consent': consent, if (answers['mode'] == 'online') 'campus': 'Not applicable'})).timeout(const Duration(seconds: 20));
      if (response.statusCode != 201) throw Exception();
      if (mounted) setState(() => reference = jsonDecode(response.body)['reference']);
    } catch (_) { if (mounted) setState(() => error = 'Submission could not be confirmed. Please try again shortly.'); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> dashboard() async {
    setState(() { admin = true; busy = true; error = null; summary = null; });
    try {
      final response = await http.get(endpoint('summary')).timeout(const Duration(seconds: 15));
      if (response.statusCode != 200) throw Exception();
      if (mounted) setState(() => summary = jsonDecode(response.body));
    } catch (_) { if (mounted) setState(() => error = 'Sign in to the existing Tutor portal as a platform administrator, then retry.'); }
    finally { if (mounted) setState(() => busy = false); }
  }
  Widget choice(String key, String label, Map<String, String> values) => Padding(
    padding: const EdgeInsets.only(bottom: 16),
    child: DropdownButtonFormField<String>(
      value: values.containsKey(answers[key]) ? answers[key] : null,
      decoration: InputDecoration(labelText: label, border: const OutlineInputBorder()),
      isExpanded: true,
      items: values.entries.map((e) => DropdownMenuItem(value: e.key, child: Text(e.value))).toList(),
      onChanged: busy ? null : (v) => setState(() { answers[key] = v!; if (key == 'mode') answers.remove('campus'); }),
      validator: (v) => v == null ? 'Please select an option' : null,
    ),
  );
  Map<String,String> catalog(String key) => {for (final item in options![key] as List) item.toString(): item.toString()};
  Widget section(String label, Widget child) => Card(child: Padding(padding: const EdgeInsets.all(20), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [Text(label, style: Theme.of(context).textTheme.titleLarge), const SizedBox(height: 16), child])));
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Ithute School'), actions: [TextButton(onPressed: busy ? null : () { if (admin) {setState(() {admin=false; error=null;});} else {dashboard();} }, child: Text(admin ? 'Survey' : 'Admin'))]),
    body: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 780), child: ListView(padding: const EdgeInsets.all(20), children: [
      Container(padding: const EdgeInsets.all(24), decoration: BoxDecoration(color: const Color(0xff123d3d), borderRadius: BorderRadius.circular(20)), child: const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('LEARN • BUILD • GROW', style: TextStyle(color: Color(0xffa9ddd5), fontWeight: FontWeight.bold)),
        SizedBox(height: 10), Text('Shape your future with Ithute.', style: TextStyle(fontSize: 32, fontWeight: FontWeight.bold, color: Colors.white)),
        SizedBox(height: 10), Text('Help us decide where to open our first physical technology campus in Lesotho. Online learning is also being planned.', style: TextStyle(color: Colors.white, fontSize: 16)),
      ])),
      const SizedBox(height: 16),
      if (error != null) Padding(padding: const EdgeInsets.all(12), child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
      if (admin) ...[
        if (busy) const LinearProgressIndicator(),
        if (summary == null && !busy) FilledButton(onPressed: dashboard, child: const Text('Retry dashboard')),
        if (summary != null) ...[
          section('Total survey responses', Text('${summary!['total']}', style: const TextStyle(fontSize: 36, fontWeight: FontWeight.bold))),
          for (final key in ['ready_campus','campus','district','courses','mode','budget','schedule','device','internet','readiness'])
            section(key.replaceAll('_',' '), Column(children: [
              for (final entry in (summary![key] as Map).entries)
                ListTile(title: Text(entry.key.toString()), trailing: Text(entry.value.toString())),
            ])),
        ],
      ] else if (reference != null) section('Thank you!', Text('Your anonymous response was received. This is not an admission or payment request. Reference: $reference'))
      else if (options == null) ...[if (error == null) const LinearProgressIndicator() else FilledButton(onPressed: load, child: const Text('Retry'))]
      else Form(key: form, child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        section('1. Your location', Column(children: [
          choice('district','District',catalog('districts')),
          TextFormField(controller: town, enabled: !busy, maxLength: 100, decoration: const InputDecoration(labelText: 'Town or village (not street address)', border: OutlineInputBorder()), validator: (v) => (v ?? '').trim().length < 2 ? 'Enter your town or village' : null),
          choice('mode','Learning preference',{'online':'Online', 'physical':'Physical classroom', 'hybrid':'Both'}),
          if (answers['mode'] != 'online') choice('campus','Preferred campus',catalog('campuses')..remove('Not applicable')),
        ])),
        section('2. What would you like to learn?', Column(children: [
          for (final course in catalog('courses').keys) CheckboxListTile(contentPadding: EdgeInsets.zero, title: Text(course), value: courses.contains(course), onChanged: busy ? null : (v) => setState(() {if(v == true) {courses.add(course);} else {courses.remove(course);}})),
        ])),
        section('3. Your learning needs', Column(children: [
          choice('budget','Affordable monthly tuition',{'under200':'Below M200','200-399':'M200–399','400-599':'M400–599','600-999':'M600–999','1000+':'M1,000 or more','unsure':'Not sure'}),
          choice('schedule','Preferred schedule',{'weekday':'Weekdays','evening':'Evenings','weekend':'Weekends','flexible':'Flexible'}),
          choice('device','Device access',{'computer':'Computer','phone':'Phone only','none':'None'}),
          choice('internet','Internet access',{'reliable':'Reliable','limited':'Limited data / access','none':'None'}),
          choice('readiness','When would you enrol?',{'ready':'Ready when classes open','later':'Later','exploring':'Just exploring'}),
        ])),
        CheckboxListTile(title: const Text('I agree to Ithute using these anonymous answers for school planning. This is not an admission application.'), value: consent, onChanged: busy ? null : (v) => setState(() => consent = v ?? false)),
        FilledButton(onPressed: busy ? null : submit, child: Padding(padding: const EdgeInsets.all(14), child: Text(busy ? 'Submitting…' : 'Submit interest'))),
      ])),
    ]))),
  );
}
