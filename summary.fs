// Résumé compact du modèle : une ligne par objet (classe, position, liaisons).
Object m = model();
string s = "temps=" + string.fromNum(Model.time, 2) + "\n";
for (int i = 1; i <= m.subnodes.length; i++) {
	treenode n = m.subnodes[i];
	if (n.name == "Tools")
		continue;
	Object o = n;
	string line = o.name + " [" + getname(classobject(o)) + "] @" + string.fromNum(o.location.x, 1) + "," + string.fromNum(o.location.y, 1);
	if (o.outObjects.length) {
		line += " ->";
		for (int j = 1; j <= o.outObjects.length; j++)
			line += " " + o.outObjects[j].name;
	}
	if (o.centerObjects.length) {
		line += " ~";
		for (int j = 1; j <= o.centerObjects.length; j++)
			line += " " + o.centerObjects[j].name;
	}
	s += line + "\n";
}
return s;
