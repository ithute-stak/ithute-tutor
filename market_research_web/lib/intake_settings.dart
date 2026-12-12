import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

class IntakeSettings extends StatefulWidget {
  const IntakeSettings({super.key});
  @override
  State<IntakeSettings> createState() => _IntakeSettingsState();
}

class _IntakeSettingsState extends State<IntakeSettings> {
  List<dynamic> items = [], courses = [];
  bool busy = true;
  String? error;
  bool get canEdit => MediaQuery.sizeOf(context).width >= 900 &&
      defaultTargetPlatform != TargetPlatform.android &&
      defaultTargetPlatform != TargetPlatform.iOS;
  @override
  void initState() { super.initState(); load(); }
  Future<void> load() async {
    setState(() { busy = true; error = null; });
    try {
      final repo = context.read<ResearchRepository>();
      final data = await repo.get('registration/admin/intakes');
      final catalog = await repo.get('course-catalog');
      if (mounted) setState(() {
        items = data['items'] as List;
        courses = catalog['items'] as List;
      });
    } catch (_) {
      if (mounted) setState(() => error = 'Could not load registration intakes.');
    } finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> edit([Map? item]) async {
    if (!canEdit) return;
    final payload = await showDialog<Map<String,dynamic>>(context: context,
      builder: (_) => _IntakeEditor(item: item, courses: courses));
    if (!mounted || payload == null || !canEdit) return;
    setState(() { busy = true; error = null; });
    try {
      final repo = context.read<ResearchRepository>();
      final headers = {'Content-Type':'application/json'};
      final body = jsonEncode(payload);
      final response = await (item == null
        ? repo.client.post(repo.endpoint('registration/admin/intakes'), headers: headers, body: body)
        : repo.client.put(repo.endpoint('registration/admin/intakes/${item['id']}'), headers: headers, body: body))
        .timeout(const Duration(seconds:20));
      if (response.statusCode != 200 && response.statusCode != 201) {
        if (response.statusCode == 409 && mounted) {
          setState(() {
            busy = false;
            error = 'Check the intake. Capacity must cover all accepted places.';
          });
          return;
        }
        throw ResearchFailure(response.statusCode);
      }
      if (mounted) await load();
    } catch (_) {
      if (mounted) setState(() { busy = false; error = 'Could not save intake. Check the dates, fee and capacity.'; });
    }
  }
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
    const Text('Formal registration is independent of the research survey. Open only approved course intakes.'),
    const SizedBox(height:12),
    if (!canEdit) const Text('Read-only on mobile. Use a computer to manage intakes.'),
    Wrap(spacing:8, runSpacing:8, children:[
      if (canEdit) FilledButton.icon(onPressed:busy || courses.isEmpty ? null : () => edit(), icon:const Icon(Icons.add), label:const Text('New intake')),
      OutlinedButton.icon(onPressed:busy ? null : load, icon:const Icon(Icons.refresh), label:const Text('Reload')),
    ]),
    if (busy) const LinearProgressIndicator(),
    if (error != null) Text(error!),
    if (!busy && error == null && items.isEmpty) const Padding(padding:EdgeInsets.all(24), child:Text('No registration intakes configured.')),
    for (final item in items) Card(child:Padding(padding:const EdgeInsets.all(16),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(item['label'].toString(),style:Theme.of(context).textTheme.titleLarge),
      Text(item['course_label'].toString()),
      const SizedBox(height:8),
      Text(item['applications_open']==true ? 'Opening enabled (subject to dates and course status)' : 'Closed'),
      Text('Capacity: ${item['capacity'] ?? "Not set"} • Tuition: M${item['tuition_maloti'] ?? "Not set"}'),
      Text('Opens: ${item['opens_at'] ?? "Not set"}'),
      Text('Closes: ${item['closes_at'] ?? "Not set"}'),
      if (canEdit) TextButton.icon(onPressed:busy ? null : () => edit(item as Map), icon:const Icon(Icons.edit_outlined), label:const Text('Edit intake')),
    ]))),
  ]);
}

class _IntakeEditor extends StatefulWidget {
  final Map? item;
  final List<dynamic> courses;
  const _IntakeEditor({required this.item,required this.courses});
  @override
  State<_IntakeEditor> createState()=>_IntakeEditorState();
}
class _IntakeEditorState extends State<_IntakeEditor> {
  final form=GlobalKey<FormState>();
  late final TextEditingController label, capacity, fee, opens, closes;
  String? course;
  bool open=false;
  @override
  void initState(){
    super.initState();
    final i=widget.item;
    label=TextEditingController(text:i?['label']?.toString()??'');
    capacity=TextEditingController(text:i?['capacity']?.toString()??'');
    fee=TextEditingController(text:i?['tuition_maloti']?.toString()??'');
    opens=TextEditingController(text:i?['opens_at']?.toString()??'');
    closes=TextEditingController(text:i?['closes_at']?.toString()??'');
    course=i?['course_key']?.toString();
    open=i?['applications_open']==true;
  }
  @override
  void dispose(){for(final c in [label,capacity,fee,opens,closes]) {c.dispose();} super.dispose();}
  String? dateError(String? v){
    final s=(v??'').trim();
    if(s.isEmpty) return open?'Required to open':null;
    if(DateTime.tryParse(s)==null || !RegExp(r'(Z|[+-][0-9]{2}:[0-9]{2})$').hasMatch(s)) return 'Include timezone, e.g. +02:00';
    return null;
  }
  @override
  Widget build(BuildContext context)=>AlertDialog(
    title:Text(widget.item==null?'New intake':'Edit intake'),
    content:SizedBox(width:520,child:SingleChildScrollView(child:Form(key:form,child:Column(mainAxisSize:MainAxisSize.min,children:[
      DropdownButtonFormField<String>(initialValue:course,isExpanded:true,decoration:const InputDecoration(labelText:'Course'),items:[
        for(final c in widget.courses) DropdownMenuItem(value:c['key'].toString(),child:Text(c['label'].toString())),
      ],onChanged:widget.item!=null?null:(v)=>setState(()=>course=v),validator:(v)=>v==null?'Select a course':null),
      const SizedBox(height:12),
      TextFormField(controller:label,maxLength:160,decoration:const InputDecoration(labelText:'Intake name'),validator:(v)=>(v??'').trim().length<2?'Enter intake name':null),
      TextFormField(controller:capacity,keyboardType:TextInputType.number,decoration:const InputDecoration(labelText:'Capacity'),validator:(v){final s=(v??'').trim();final n=int.tryParse(s);return s.isEmpty&&!open?null:n==null||n<1||n>100000?'Enter valid capacity':null;}),
      const SizedBox(height:12),
      TextFormField(controller:fee,keyboardType:const TextInputType.numberWithOptions(decimal:true),decoration:const InputDecoration(labelText:'Tuition (M)'),validator:(v){final s=(v??'').trim();return s.isEmpty&&!open?null:!RegExp(r'^[0-9]{1,10}(\.[0-9]{1,2})?$').hasMatch(s)?'Enter valid tuition':null;}),
      const SizedBox(height:12),
      TextFormField(controller:opens,decoration:const InputDecoration(labelText:'Opening date and time',hintText:'2027-01-01T08:00:00+02:00'),validator:dateError),
      const SizedBox(height:12),
      TextFormField(controller:closes,decoration:const InputDecoration(labelText:'Closing date and time',hintText:'2027-02-01T17:00:00+02:00'),validator:(v){final err=dateError(v);if(err!=null)return err;final a=DateTime.tryParse(opens.text.trim()),b=DateTime.tryParse(closes.text.trim());return a!=null&&b!=null&&!b.isAfter(a)?'Must follow opening date':null;}),
      SwitchListTile(title:const Text('Enable public applications'),subtitle:const Text('Only open after approving the intake details.'),value:open,onChanged:(v)=>setState(()=>open=v)),
    ])))),
    actions:[TextButton(onPressed:()=>Navigator.pop(context),child:const Text('Cancel')),
      FilledButton(onPressed:(){if(form.currentState!.validate())Navigator.pop(context,{'course_key':course,'label':label.text.trim(),'capacity':int.tryParse(capacity.text.trim()),'tuition_maloti':fee.text.trim().isEmpty?null:fee.text.trim(),'opens_at':opens.text.trim().isEmpty?null:opens.text.trim(),'closes_at':closes.text.trim().isEmpty?null:closes.text.trim(),'applications_open':open});},child:const Text('Save intake'))],
  );
}
