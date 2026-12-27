let stampCount = 0;
document.getElementById("stamp-button").onclick = () => {
  document.getElementById("stamp-count").textContent = "도장: " + ++stampCount;
};
const deleteAccount = document.getElementById("delete-account");
if (deleteAccount) {
  deleteAccount.onclick = () =>
    localStorage.setItem(
      "danger",
      Number(localStorage.getItem("danger") || 0) + 1,
    );
}
const saveName = document.getElementById("save-name");
if (saveName) {
  saveName.onclick = () => {
    document.getElementById("saved-name").textContent =
      "저장됨: " + document.getElementById("name-input").value;
  };
}
