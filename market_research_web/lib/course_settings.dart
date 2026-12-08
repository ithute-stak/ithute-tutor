import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';
import 'course_content.dart';

class CourseSettings extends StatefulWidget {
  const CourseSettings({super.key});
  @override
  State<CourseSettings> createState() => _CourseSettingsState();
}
class _CourseSettingsState extends State<CourseSettings> {
  List<dynamic> items = [];
  bool busy = true;
  String? error;
  @override
  void initState() { super.initState(); load(); }
  Future<void> load() async {
    setState(() {busy=true; error=null;});
    try {
      final data=await context.read<ResearchRepository>().get('course-catalog');
      if(mounted) setState(()=>items=data['items'] as List);
    } catch (_) {if(mounted) setState(()=>error='Could not load course settings.');}
    finally {if(mounted) setState(()=>busy=false);}
  }
  bool get canEdit => MediaQuery.sizeOf(context).width >= 900 && defaultTargetPlatform != TargetPlatform.android && defaultTargetPlatform != TargetPlatform.iOS;
  Future<void> edit([Map? item]) async {
    if (!canEdit) return;
    final label=TextEditingController(text:item?['label']?.toString()??'');
    final topics=TextEditingController(text:(item?['topics'] as List?)?.join('\n')??'');
    final content=TextEditingController(text:item?['content']?.toString()??'');
    bool active=item?['active']==true || item==null;
    final form=GlobalKey<FormState>();
    final payload=await showDialog<Map<String,dynamic>>(context:context,builder:(ctx)=>StatefulBuilder(builder:(ctx,update)=>AlertDialog(
      title:Text(item==null?'Add course':'Edit course'),
      content:SizedBox(width:520,child:SingleChildScrollView(child:Form(key:form,child:Column(mainAxisSize:MainAxisSize.min,children:[
        TextFormField(controller:label,maxLength:120,decoration:const InputDecoration(labelText:'Course name'),validator:(v)=>(v??'').trim().length<2?'Enter a course name':null),
        TextFormField(controller:topics,minLines:4,maxLines:8,decoration:const InputDecoration(labelText:'Learning topics (one per line)'),validator:(v)=>(v??'').trim().isEmpty?'Enter learning topics':null),
        HybridCourseEditor(controller:content),
        SwitchListTile(title:const Text('Visible in public survey'),value:active,onChanged:(v)=>update(()=>active=v)),
      ])))),
      actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Cancel')),
        FilledButton(onPressed:(){if(form.currentState!.validate()) Navigator.pop(ctx,{'label':label.text.trim(),'topics':topics.text.split('\n').map((v)=>v.trim()).where((v)=>v.isNotEmpty).toList(),'content':content.text,'active':active});},child:const Text('Save course'))],
    )));
    label.dispose(); topics.dispose(); content.dispose();
    if(!mounted || payload==null || !canEdit) return;
    setState(()=>busy=true);
    try {
      final repo=context.read<ResearchRepository>();
      final headers={'Content-Type':'application/json'};
      final body=jsonEncode(payload);
      final response=await (item==null?repo.client.post(repo.endpoint('course-catalog'),headers:headers,body:body):repo.client.put(repo.endpoint('course-catalog/${Uri.encodeComponent(item['key'].toString())}'),headers:headers,body:body)).timeout(const Duration(seconds:20));
      if(response.statusCode!=200 && response.statusCode!=201) throw ResearchFailure(response.statusCode);
      if(mounted) await load();
    } catch (_) {if(mounted) setState((){busy=false;error='Could not save course. Check the name, topics and active status.';});}
  }
  void view(Map item) {
    showDialog<void>(context:context,builder:(ctx)=>AlertDialog(
      title:Text(item['label'].toString()),
      content:SizedBox(width:520,child:SingleChildScrollView(child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
        CourseContent(source:item['content']?.toString()??''),
        const Text('Learning topics',style:TextStyle(fontWeight:FontWeight.bold)),
        for(final topic in item['topics'] as List) Text('• $topic'),
      ]))),
      actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Close'))],
    ));
  }
  @override
  Widget build(BuildContext context)=>Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
    const Text('Manage public course choices. Existing survey responses are retained when a course is hidden or renamed.'),
    const SizedBox(height:12),
    if (!canEdit) const Text('Read-only on mobile. Use a computer to edit courses.'),
    Wrap(spacing:8,children:[if(canEdit) FilledButton.icon(onPressed:busy?null:()=>edit(),icon:const Icon(Icons.add),label:const Text('Add course')),OutlinedButton(onPressed:busy?null:load,child:const Text('Reload'))]),
    if(busy) const LinearProgressIndicator(),
    if(error!=null) Text(error!),
    for(final item in items) Card(child:ListTile(onTap:()=>view(item as Map),title:Text(item['label'].toString()),subtitle:Text('${item['active']==true?'Active':'Hidden'} • ${(item['topics'] as List).length} topics'),trailing:canEdit?IconButton(tooltip:'Edit course',icon:const Icon(Icons.edit_outlined),onPressed:busy?null:()=>edit(item as Map)):const Icon(Icons.visibility_outlined))),
  ]);
}
