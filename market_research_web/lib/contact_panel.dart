import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

class ContactState {
  const ContactState({this.name = '', this.phone = '', this.adult = false, this.consent = false, this.busy = false, this.done = false, this.error});
  final String name, phone;
  final bool adult, consent, busy, done;
  final String? error;
  bool get valid => name.trim().length >= 2 && RegExp(r'^(\+266|266)?[0-9]{8}$').hasMatch(phone.replaceAll(RegExp(r'[ ()-]'), '')) && adult && consent;
}
class ContactCubit extends Cubit<ContactState> {
  ContactCubit(this.repo, this.reference): super(const ContactState());
  final ResearchRepository repo;
  final String reference;
  void change({String? name, String? phone, bool? adult, bool? consent}) {
    if (state.busy || state.done) return;
    emit(ContactState(name: name ?? state.name, phone: phone ?? state.phone, adult: adult ?? state.adult, consent: consent ?? state.consent));
  }
  Future<void> submit() async {
    final s = state;
    if (!s.valid || s.busy || s.done) return;
    emit(ContactState(name:s.name, phone:s.phone, adult:s.adult, consent:s.consent, busy:true));
    try {
      await repo.registerContact({'response_id':reference, 'full_name':s.name.trim(), 'phone':s.phone, 'adult':s.adult, 'consent':s.consent});
      if (!isClosed) emit(const ContactState(done:true));
    } catch (e) {
      if (!isClosed) emit(ContactState(name:s.name, phone:s.phone, adult:s.adult, consent:s.consent, error: e is ResearchFailure && e.status == 409 ? 'Contact already registered for this response.' : 'Could not register. Please check your details and try again.'));
    }
  }
}
class ContactPanel extends StatelessWidget {
  const ContactPanel({super.key, required this.reference});
  final String reference;
  @override
  Widget build(BuildContext context) => BlocProvider(
    create: (context) => ContactCubit(context.read<ResearchRepository>(), reference),
    child: BlocBuilder<ContactCubit,ContactState>(builder: (context,s) {
      final cubit = context.read<ContactCubit>();
      return Card(child: Padding(padding: const EdgeInsets.all(16), child: AnimatedSize(duration: const Duration(milliseconds:250), child: Column(crossAxisAlignment:CrossAxisAlignment.stretch, children:[
        if (s.done) const Text('Contact preference saved. Thank you!', style: TextStyle(fontWeight:FontWeight.bold))
        else ...[
          const Text('Want enrolment updates?', style:TextStyle(fontSize:20, fontWeight:FontWeight.bold)),
          const Text('Optional. Your survey is already complete. Provide contact details only if you want Ithute to contact you about future enrolment.'),
          const SizedBox(height:12),
          TextFormField(enabled:!s.busy, maxLength:120, decoration:const InputDecoration(labelText:'Full name'), onChanged:(v)=>cubit.change(name:v)),
          TextFormField(enabled:!s.busy, maxLength:30, keyboardType:TextInputType.phone, decoration:const InputDecoration(labelText:'Lesotho phone number', hintText:'+266 12345678'), onChanged:(v)=>cubit.change(phone:v)),
          CheckboxListTile(contentPadding:EdgeInsets.zero, value:s.adult, onChanged:s.busy?null:(v)=>cubit.change(adult:v), title:const Text('I am 18 or older')),
          CheckboxListTile(contentPadding:EdgeInsets.zero, value:s.consent, onChanged:s.busy?null:(v)=>cubit.change(consent:v), title:const Text('I agree to Ithute contacting me about enrolment')),
          if(s.error != null) Text(s.error!, style:TextStyle(color:Theme.of(context).colorScheme.error)),
          FilledButton(onPressed:s.valid&&!s.busy?cubit.submit:null, child:Text(s.busy?'Saving…':'Request enrolment updates')),
        ]
      ]))));
    }),
  );
}
class DirectoryCubit extends Cubit<Map<String,dynamic>> {
  DirectoryCubit(this.repo):super(const {});
  final ResearchRepository repo;
  String query = '', district = '';
  int pageSize = 20;
  int _generation = 0;
  Future<void> load([int offset=0]) async {
    final generation = ++_generation;
    emit({'loading':true});
    try {
      final params = Uri(queryParameters: {'limit':'$pageSize','offset':'$offset','q':query,'district':district}).query;
      final data=await repo.get('contacts?$params');
      if(!isClosed && generation == _generation) emit({...data,'offset':offset});
    } catch (_) { if(!isClosed && generation == _generation) emit({'error':true}); }
  }
  void hide() { _generation++; emit({}); }
}
class ContactDirectory extends StatelessWidget {
  const ContactDirectory({super.key});
  static const districts = ['Maseru','Leribe','Berea','Botha-Bothe','Mafeteng',"Mohale's Hoek",'Quthing',"Qacha's Nek",'Thaba-Tseka','Mokhotlong'];
  @override
  Widget build(BuildContext context)=>BlocProvider(create:(context)=>DirectoryCubit(context.read<ResearchRepository>()),child:BlocBuilder<DirectoryCubit,Map<String,dynamic>>(builder:(context,s){
    final cubit=context.read<DirectoryCubit>();
    final items=s['items'] as List? ?? [];
    final offset=s['offset'] as int? ?? 0;
    final total=s['total'] as int? ?? 0;
    final busy=s['loading']==true;
    return Card(child:Padding(padding:const EdgeInsets.all(16),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
      const Text('Prospective students',style:TextStyle(fontSize:20,fontWeight:FontWeight.bold)),
      const Text('Private, consented contact details. Phone numbers are not verified.'),
      const SizedBox(height:16),
      TextFormField(initialValue:cubit.query, maxLength:120, enabled:!busy,
        decoration:const InputDecoration(labelText:'Search name or phone',prefixIcon:Icon(Icons.search)),
        onChanged:(v)=>cubit.query=v, onFieldSubmitted:(_)=>cubit.load()),
      const SizedBox(height:8),
      DropdownButtonFormField<String>(initialValue:cubit.district,isExpanded:true,
        decoration:const InputDecoration(labelText:'District'),
        items:[const DropdownMenuItem(value:'',child:Text('All districts')),
          for(final district in districts) DropdownMenuItem(value:district,child:Text(district))],
        onChanged:busy?null:(v){cubit.district=v??'';cubit.load();}),
      const SizedBox(height:8),
      Wrap(spacing:8,runSpacing:8,children:[
        FilledButton.icon(onPressed:busy?null:()=>cubit.load(),icon:const Icon(Icons.search),label:Text(s.isEmpty?'View contacts':'Apply filters')),
        if(!s.isEmpty) OutlinedButton(onPressed:cubit.hide,child:const Text('Hide contacts')),
      ]),
      if(busy) const LinearProgressIndicator(),
      if(s['error']==true) const Text('Could not load contacts. Please retry.'),
      if(s.containsKey('items')) ...[
        const SizedBox(height:12),
        Text(total==0?'No matching contacts.':'Showing ${offset+1}–${offset+items.length} of $total contacts'),
        for(final item in items) ListTile(contentPadding:EdgeInsets.zero,title:Text(item['full_name'].toString()),subtitle:Text("${item['phone']} · ${item['district']}\nCampus: ${item['campus'] ?? 'Not specified'}")),
        Wrap(spacing:8,runSpacing:8,children:[
          OutlinedButton(onPressed:offset>0?()=>cubit.load(offset-cubit.pageSize):null,child:const Text('Previous')),
          OutlinedButton(onPressed:offset+cubit.pageSize<total?()=>cubit.load(offset+cubit.pageSize):null,child:const Text('Next')),
        ]),
      ],
    ])));
  }));
}
