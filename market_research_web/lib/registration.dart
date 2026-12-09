import 'dart:convert';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';
import 'research_bloc.dart';

String registrationKey() {
  final random = Random.secure();
  final bytes = List.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2,'0')).join();
  return '${hex.substring(0,8)}-${hex.substring(8,12)}-${hex.substring(12,16)}-${hex.substring(16,20)}-${hex.substring(20)}';
}

class RegistrationPage extends StatefulWidget {
  const RegistrationPage({super.key});
  @override
  State<RegistrationPage> createState()=>_RegistrationPageState();
}

class _RegistrationPageState extends State<RegistrationPage> {
  final form=GlobalKey<FormState>();
  final first=TextEditingController(), last=TextEditingController(), phone=TextEditingController();
  List<dynamic> intakes=[];
  Map? selected;
  bool loading=true, sending=false, adult=false, consent=false;
  String? error, reference, key, previousBody;
  @override
  void initState(){super.initState();load();}
  @override
  void dispose(){first.dispose();last.dispose();phone.dispose();super.dispose();}
  Future<void> load() async {
    setState((){loading=true;error=null;});
    try {
      final data=await context.read<ResearchRepository>().get('registration/intakes');
      if(mounted)setState(()=>intakes=data['items'] as List);
    } catch(_){if(mounted)setState(()=>error='Could not load available intakes. Please try again.');}
    finally{if(mounted)setState(()=>loading=false);}
  }
  Future<void> submit() async {
    if(sending || !form.currentState!.validate() || !adult || !consent)return;
    final body=jsonEncode({'intake_id':selected!['id'],'first_name':first.text.trim(),'last_name':last.text.trim(),'phone':phone.text.trim(),'adult':adult,'consent':consent});
    if(previousBody!=body || key==null){key=registrationKey();previousBody=body;}
    setState((){sending=true;error=null;});
    try {
      final repo=context.read<ResearchRepository>();
      final r=await repo.client.post(repo.endpoint('registration/applications'),headers:{'Content-Type':'application/json','Idempotency-Key':key!},body:body).timeout(const Duration(seconds:20));
      if(r.statusCode!=201)throw ResearchFailure(r.statusCode);
      final data=jsonDecode(r.body) as Map;
      if(mounted)setState(()=>reference=data['reference'] as String);
    } catch(_){if(mounted)setState(()=>error='Application not confirmed. Retry with the same details, or check whether the intake is still open.');}
    finally{if(mounted)setState(()=>sending=false);}
  }
  @override
  Widget build(BuildContext context)=>Scaffold(
    appBar:AppBar(title:const Text('Ithute School'),flexibleSpace:const DecoratedBox(decoration:BoxDecoration(gradient:LinearGradient(colors:[Color(0xff103e43),Color(0xff12665e)]))),actions:[
      TextButton(onPressed:sending?null:()=>launchUrl(Uri.base.resolve('/research/'),webOnlyWindowName:'_self'),child:const Text('Survey',style:TextStyle(color:Colors.white))),
    ]),
    body:SafeArea(child:Center(child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:760),child:ListView(padding:const EdgeInsets.all(20),children:[
      Text('Student registration',style:Theme.of(context).textTheme.headlineMedium),
      const SizedBox(height:8),
      if(reference!=null)...[
        const Icon(Icons.check_circle_outline,size:64,color:Color(0xff12665e)),
        const Text('Application received. This is not an admission offer.'),
        const SizedBox(height:12),
        const Text('Keep your application reference:'),
        SelectableText(reference!),
      ]else if(selected==null)...[
        const Text('Choose an available intake to apply. This is separate from our research questionnaire.'),
        const SizedBox(height:16),
        if(loading)const LinearProgressIndicator(),
        if(!loading && error==null && intakes.isEmpty)const Card(child:Padding(padding:EdgeInsets.all(24),child:Text('Applications are not open at the moment. Please check again later.'))),
        for(final item in intakes)Card(child:ListTile(title:Text(item['label'].toString()),subtitle:Text('${item['course']} • Tuition: M${item['tuition_maloti'] ?? "Not set"}'),trailing:const Icon(Icons.chevron_right),onTap:()=>setState((){selected=item as Map;error=null;}))),
        OutlinedButton.icon(onPressed:loading?null:load,icon:const Icon(Icons.refresh),label:const Text('Refresh available intakes')),
      ]else...[
        Text(selected!['label'].toString(),style:Theme.of(context).textTheme.titleLarge),
        Text('Tuition: M${selected!['tuition_maloti']}'),
        const SizedBox(height:16),
        Form(key:form,child:Column(children:[
          TextFormField(controller:first,enabled:!sending,maxLength:120,decoration:const InputDecoration(labelText:'First name'),validator:(v)=>(v??'').trim().isEmpty?'Enter first name':null),
          TextFormField(controller:last,enabled:!sending,maxLength:120,decoration:const InputDecoration(labelText:'Last name'),validator:(v)=>(v??'').trim().isEmpty?'Enter last name':null),
          TextFormField(controller:phone,enabled:!sending,keyboardType:TextInputType.phone,decoration:const InputDecoration(labelText:'Phone number',hintText:'+266...'),validator:(v)=>RegExp(r'^\+?[0-9]{8,15}$').hasMatch((v??'').trim())?null:'Enter a valid phone number'),
          CheckboxListTile(value:adult,onChanged:sending?null:(v)=>setState(()=>adult=v==true),title:const Text('I am 18 years or older.')),
          CheckboxListTile(value:consent,onChanged:sending?null:(v)=>setState(()=>consent=v==true),title:const Text('I agree to Ithute School using my submitted details to process and contact me about this application.')),
          const Text('Submitting does not guarantee admission or require payment now.'),
          const SizedBox(height:16),
          FilledButton(onPressed:sending||!adult||!consent?null:submit,child:Text(sending?'Submitting…':'Submit application')),
          TextButton(onPressed:sending?null:()=>setState((){selected=null;error=null;}),child:const Text('Back to intakes')),
        ])),
      ],
      if(error!=null)Padding(padding:const EdgeInsets.all(12),child:Text(error!,style:TextStyle(color:Theme.of(context).colorScheme.error))),
    ])))),
  );
}
